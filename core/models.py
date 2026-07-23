from django.db import models
from django.utils import timezone
from decimal import Decimal
from datetime import date, time, datetime
from django.db.models import Sum

from django.contrib.auth.models import AbstractUser
from django.db import transaction


def _ingredient_cost_total(ingredients, amount_attr):
    """Суммарная стоимость ингредиентов: Σ(количество × цена корма), руб."""
    total = Decimal('0')
    for ing in ingredients:
        price = ing.feed.price_per_kg_rub
        if price is not None:
            total += getattr(ing, amount_attr) * price
    return total.quantize(Decimal('0.01'))


class User(AbstractUser):
    """Пользователи системы"""
    ROLE_CHOICES = [
        ('zootechnician', 'Зоотехник'),
        ('operator', 'Оператор кормораздатчика'),
        ('veterinarian', 'Ветеринар'),
        ('admin', 'Администратор'),
    ]
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='operator')
    phone = models.CharField(max_length=20, blank=True, verbose_name='Телефон')
    primary_mixer = models.ForeignKey(
        'Mixer',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='Основной миксер'
    )
    groups = models.ManyToManyField(
        'auth.Group',
        related_name='core_users',
        blank=True,
        verbose_name='Группы'
    )
    user_permissions = models.ManyToManyField(
        'auth.Permission',
        related_name='core_users',
        blank=True,
        verbose_name='Права доступа'
    )
    
    class Meta:
        db_table = 'users'
        verbose_name = 'Пользователь'
        verbose_name_plural = 'Пользователи'
    
    def __str__(self):
        return f"{self.get_full_name() or self.username} ({self.get_role_display()})"


# ========== 1. СПРАВОЧНИКИ ==========

class AnimalGroups(models.Model):
    group_id = models.AutoField(primary_key=True, verbose_name='ID группы')
    group_name = models.CharField(max_length=50, verbose_name='Название группы')
    species = models.CharField(max_length=20, verbose_name='Вид', default='КРС')
    avg_weight_kg = models.DecimalField(max_digits=6, decimal_places=1, verbose_name='Средняя живая масса, кг', null=True, blank=True)
    avg_milk_kg = models.DecimalField(max_digits=6, decimal_places=1, verbose_name='Средний удой, кг/сут', null=True, blank=True)
    avg_daily_gain_g = models.IntegerField(verbose_name='Плановый прирост, г/сут', null=True, blank=True)
    head_count = models.IntegerField(verbose_name='Количество голов', default=0)
    
    class Meta:
        db_table = 'animal_groups'
        verbose_name = 'Группа животных'
        verbose_name_plural = 'Группы животных'
    
    def __str__(self):
        return f"{self.group_name} ({self.head_count} голов)"


class Section(models.Model):
    section_id = models.AutoField(primary_key=True, verbose_name='ID секции')
    section_name = models.CharField(max_length=50, verbose_name='Название секции')
    capacity = models.IntegerField(verbose_name='Вместимость, голов')
    current_group = models.ForeignKey(
        AnimalGroups,
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='sections',
        verbose_name='Текущая группа'
    )
    
    class Meta:
        db_table = 'sections'
        verbose_name = 'Секция'
        verbose_name_plural = 'Секции'
    
    def __str__(self):
        return f"{self.section_name} ({self.capacity} мест)"


class Animal(models.Model):
    PREGNANCY_CHOICES = [
        ('open', 'Яловая (открытая)'),
        ('heat', 'В охоте'),
        ('pregnant', 'Стельная'),
        ('dry', 'Сухостойная'),
        ('lactating', 'Дойная'),
    ]

    animal_id = models.CharField(primary_key=True, max_length=20, verbose_name='Индивидуальный номер')
    group = models.ForeignKey(AnimalGroups, on_delete=models.SET_NULL, null=True, blank=True, related_name='animals', verbose_name='Группа')
    section = models.ForeignKey(
        Section, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='animals', verbose_name='Секция/Локация'
    )
    sex = models.CharField(max_length=10, choices=[('cow', 'Корова'), ('heifer', 'Телка'), ('bull', 'Бык'), ('calf', 'Теленок')], null=True, blank=True, verbose_name='Пол')
    birth_date = models.DateField(verbose_name='Дата рождения', null=True, blank=True)
    arrival_date = models.DateField(verbose_name='Дата поступления', null=True, blank=True)
    status = models.CharField(max_length=20, choices=[('active', 'Активна'), ('sold', 'Продана'), ('deceased', 'Умерла')], default='active', verbose_name='Статус')

    # Родословная
    sire_tag = models.CharField(max_length=20, null=True, blank=True, verbose_name='Отец (RFID/номер, текст)')
    sire = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sired_offspring', verbose_name='Отец (связь)',
        db_column='sire_fk_id',
    )
    dam = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='offspring', verbose_name='Мать'
    )

    # Воспроизводство
    lactation_number = models.IntegerField(verbose_name='Номер лактации', default=0)
    last_calving_date = models.DateField(verbose_name='Дата последнего отёла', null=True, blank=True)
    dry_date = models.DateField(verbose_name='Дата запуска (сухостоя)', null=True, blank=True)
    pregnancy_status = models.CharField(max_length=20, choices=PREGNANCY_CHOICES, default='open', verbose_name='Статус воспроизводства')
    expected_calving_date = models.DateField(verbose_name='Ожидаемая дата отёла', null=True, blank=True)

    # Вес и приплод
    weight_kg = models.DecimalField(max_digits=6, decimal_places=1, verbose_name='Текущая масса, кг', null=True, blank=True)
    birth_weight_kg = models.DecimalField(max_digits=5, decimal_places=1, verbose_name='Масса при рождении, кг', null=True, blank=True)
    weaning_date = models.DateField(verbose_name='Дата отъёма', null=True, blank=True)

    # Порода и генетика
    breed = models.CharField(max_length=50, verbose_name='Порода', blank=True)
    genetic_index = models.CharField(max_length=50, verbose_name='Генетический индекс (НМЭ/племенной)', blank=True)

    # Выбытие
    exit_reason = models.CharField(max_length=50, verbose_name='Причина выбытия', blank=True)
    exit_date = models.DateField(verbose_name='Дата выбытия', null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'animals'
        verbose_name = 'Животное'
        verbose_name_plural = 'Животные'

    def __str__(self):
        return f"{self.animal_id} ({self.group.group_name if self.group else '—'})"

    @property
    def age_years(self):
        if self.birth_date:
            from datetime import date
            return (date.today() - self.birth_date).days // 365
        return None

    @property
    def days_in_milk(self):
        if self.last_calving_date:
            from datetime import date
            end = self.dry_date or date.today()
            return (end - self.last_calving_date).days
        return None

    @property
    def days_to_calving(self):
        if self.expected_calving_date:
            from datetime import date
            return (self.expected_calving_date - date.today()).days
        return None


class Feed(models.Model):
    FEED_TYPES = [
        ('silage', 'Силос'),
        ('hay', 'Сено'),
        ('concentrate', 'Концентрат'),
        ('premix', 'Премикс'),
        ('fresh_grass', 'Зелёная масса'),
        ('root_crops', 'Корнеплоды'),
        ('other', 'Другое'),
    ]
    
    feed_id = models.AutoField(primary_key=True, verbose_name='ID корма')
    feed_name = models.CharField(max_length=50, verbose_name='Наименование')
    feed_type = models.CharField(max_length=20, verbose_name='Тип', choices=FEED_TYPES)
    unit = models.CharField(max_length=10, verbose_name='Единица измерения', default='кг')
    dry_matter_pct = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Содержание сухого вещества, %', null=True, blank=True)
    moisture_pct = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Влажность, %', null=True, blank=True)
    me_mj_per_kg = models.DecimalField(max_digits=6, decimal_places=2, verbose_name='Обменная энергия, МДж/кг', null=True, blank=True)
    crude_protein_g_kg = models.DecimalField(max_digits=6, decimal_places=1, verbose_name='Сырой протеин, г/кг', null=True, blank=True)
    nfd_pct = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='НДК (клетчатка), %', null=True, blank=True)
    ca_g_kg = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Кальций, г/кг', null=True, blank=True)
    p_g_kg = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Фосфор, г/кг', null=True, blank=True)
    price_per_kg_rub = models.DecimalField(max_digits=8, decimal_places=2, verbose_name='Цена за кг, руб', null=True, blank=True)
    ash_pct = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Минералы, %', null=True, blank=True, help_text='Зола/Минералы')
    fat_pct = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Жир, %', null=True, blank=True)
    quality_grade = models.CharField(max_length=20, verbose_name='Качество', choices=[
        ('premium', 'Премиум'),
        ('standard', 'Стандартное'),
        ('basic', 'Базовое'),
    ], null=True, blank=True)
    analysis_date = models.DateField(verbose_name='Дата анализа', null=True, blank=True)
    quality_notes = models.TextField(verbose_name='Примечания по качеству', blank=True)
    
    class Meta:
        db_table = 'feeds'
        verbose_name = 'Корм'
        verbose_name_plural = 'Справочник кормов'
    
    def __str__(self):
        return f"{self.feed_name} ({self.feed_type})"


class Mixer(models.Model):
    mixer_id = models.AutoField(primary_key=True, verbose_name='ID миксера')
    mixer_name = models.CharField(max_length=30, verbose_name='Название')
    capacity_kg = models.DecimalField(max_digits=8, decimal_places=0, verbose_name='Максимальная загрузка, кг')
    is_active = models.BooleanField(verbose_name='В работе', default=True)
    is_reserved = models.BooleanField(verbose_name='Зарезервирован', default=False)
    reserved_until = models.DateTimeField(verbose_name='Резерв до', null=True, blank=True)
    reserved_by_task = models.ForeignKey(
        'TaskAssignment',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reserved_mixer',
        verbose_name='Текущее задание'
    )

    class Meta:
        db_table = 'mixers'
        verbose_name = 'Миксер'
        verbose_name_plural = 'Кормораздатчики'

    def __str__(self):
        status = 'Доступен' if self.is_active else 'Неактивен'
        reserved = ' [резерв]' if self.is_reserved else ''
        return f"{self.mixer_name} ({self.capacity_kg} кг) - {status}{reserved}"

    @property
    def is_available(self):
        if not self.is_active:
            return False
        if self.is_reserved and self.reserved_until and self.reserved_until > timezone.now():
            return False
        return True


# ========== 2. НОРМАТИВНО-ПЛАНОВЫЕ ТАБЛИЦЫ ==========

class Recipe(models.Model):
    recipe_id = models.AutoField(primary_key=True, verbose_name='ID рецепта')
    recipe_name = models.CharField(max_length=50, verbose_name='Название рецепта')
    target_groups = models.ManyToManyField(
        'AnimalGroups',
        related_name='recipes',
        verbose_name='Целевые группы'
    )
    date_created = models.DateField(verbose_name='Дата создания', auto_now_add=True)
    author = models.CharField(max_length=30, verbose_name='Зоотехник')
    mixing_time_min = models.DecimalField(
        max_digits=4, decimal_places=1, default=3.0, verbose_name='Время смешивания, мин'
    )

    class Meta:
        db_table = 'recipes'
        verbose_name = 'Рецепт рациона'
        verbose_name_plural = 'Рецепты рационов'

    def __str__(self):
        groups = ', '.join(g.group_name for g in self.target_groups.all())
        return f"{self.recipe_name} ({groups})"

    @property
    def cost_per_head_rub(self):
        return _ingredient_cost_total(self.ingredients.all(), 'kg_per_head_per_day')

    @property
    def cost_per_head_is_complete(self):
        """False, если у какого-либо ингредиента рецепта не задана цена корма
        (тогда cost_per_head_rub занижен и не отражает реальную стоимость)."""
        return all(ing.feed.price_per_kg_rub is not None for ing in self.ingredients.all())


class RecipeIngredient(models.Model):
    ingredient_id = models.AutoField(primary_key=True, verbose_name='ID ингредиента')
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name='ingredients',
        verbose_name='Рецепт'
    )
    feed = models.ForeignKey(
        Feed,
        on_delete=models.RESTRICT,
        related_name='recipe_uses',
        verbose_name='Корм'
    )
    kg_per_head_per_day = models.DecimalField(max_digits=6, decimal_places=2, verbose_name='Кг на голову в сутки')
    
    class Meta:
        db_table = 'recipe_ingredients'
        verbose_name = 'Ингредиент рецепта'
        verbose_name_plural = 'Ингредиенты рецепта'
    
    def __str__(self):
        return f"{self.recipe.recipe_name}: {self.feed.feed_name} ({self.kg_per_head_per_day} кг/голову)"


class FeedingSchedule(models.Model):
    schedule_id = models.AutoField(primary_key=True, verbose_name='ID расписания')
    section = models.ForeignKey(
        Section,
        on_delete=models.CASCADE,
        related_name='schedules',
        verbose_name='Секция'
    )
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.RESTRICT,
        related_name='schedules',
        verbose_name='Рецепт'
    )
    time_of_day = models.TimeField(verbose_name='Время кормления')
    multiplier = models.DecimalField(max_digits=4, decimal_places=2, verbose_name='Доля от суточной нормы', default=1.0)
    
    class Meta:
        db_table = 'feeding_schedule'
        verbose_name = 'Расписание кормления'
        verbose_name_plural = 'Расписания кормлений'
    
    def __str__(self):
        return f"{self.section.section_name} - {self.recipe.recipe_name} ({self.time_of_day})"

    # Признак приёма кормления (утро/день/вечер) по времени — для планшета оператора.
    MEAL_PERIODS = {
        'morning': 'Утро',
        'day': 'День',
        'evening': 'Вечер',
        'unknown': '—',
    }

    @property
    def meal_period(self):
        if not self.time_of_day:
            return 'unknown'
        hour = self.time_of_day.hour
        if hour < 12:
            return 'morning'
        if hour < 17:
            return 'day'
        return 'evening'

    @property
    def meal_period_label(self):
        return self.MEAL_PERIODS.get(self.meal_period, '—')

class DailyPlan(models.Model):
    plan_id = models.AutoField(primary_key=True, verbose_name='ID плана')
    date = models.DateField(verbose_name='Дата', default=date.today)
    schedule = models.ForeignKey(
        FeedingSchedule,
        on_delete=models.CASCADE,
        related_name='daily_plans',
        verbose_name='Расписание'
    )
    section = models.ForeignKey(
        Section,
        on_delete=models.RESTRICT,
        related_name='daily_plans',
        verbose_name='Секция'
    )
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.RESTRICT,
        related_name='daily_plans',
        verbose_name='Рецепт'
    )
    head_count = models.IntegerField(verbose_name='Поголовье на дату')
    mixer = models.ForeignKey(
        Mixer,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='daily_plans',
        verbose_name='Назначенный миксер'
    )
    generated_at = models.DateTimeField(verbose_name='Создан', auto_now_add=True)
    
    class Meta:
        db_table = 'daily_plan'
        verbose_name = 'Ежедневный план'
        verbose_name_plural = 'Ежедневные планы'
        constraints = [
            models.UniqueConstraint(
                fields=['date', 'schedule'],
                name='unique_dailyplan_date_schedule'
            ),
        ]
    
    def __str__(self):
        return f"{self.date} - {self.recipe.recipe_name} ({self.head_count} голов)"
    
    def calculate_ingredients(self):
        PlanIngredient.objects.filter(plan=self).delete()
        for recipe_ing in self.recipe.ingredients.all():
            planned_kg = (
                recipe_ing.kg_per_head_per_day
                * Decimal(self.head_count)
                * Decimal(str(self.schedule.multiplier))
            )
            PlanIngredient.objects.create(
                plan=self,
                feed=recipe_ing.feed,
                planned_kg_per_mix=round(planned_kg, 1)
            )

    @property
    def cost_per_mix_rub(self):
        return _ingredient_cost_total(self.plan_ingredients.all(), 'planned_kg_per_mix')

    @property
    def cost_per_mix_is_complete(self):
        """False, если у какого-либо ингредиента плана не задана цена корма."""
        return all(pi.feed.price_per_kg_rub is not None for pi in self.plan_ingredients.all())

    @property
    def total_planned_kg(self):
        return sum(float(pi.planned_kg_per_mix) for pi in self.plan_ingredients.all())


class PlanIngredient(models.Model):
    plan_ingredient_id = models.AutoField(primary_key=True, verbose_name='ID ингредиента плана')
    plan = models.ForeignKey(
        DailyPlan,
        on_delete=models.CASCADE,
        related_name='plan_ingredients',
        verbose_name='План'
    )
    feed = models.ForeignKey(
        Feed,
        on_delete=models.RESTRICT,
        related_name='plan_uses',
        verbose_name='Корм'
    )
    planned_kg_per_mix = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Кг на один замес')
    
    class Meta:
        db_table = 'plan_ingredients'
        verbose_name = 'Ингредиент плана'
        verbose_name_plural = 'Ингредиенты плана'
    
    def __str__(self):
        return f"{self.plan}: {self.feed.feed_name} ({self.planned_kg_per_mix} кг)"


# ========== 3. ИСПОЛНЕНИЕ ==========

class TaskAssignment(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Ожидает'),
        ('in_progress', 'В процессе'),
        ('completed', 'Завершено'),
        ('cancelled', 'Отменено'),
    ]

    task_id = models.AutoField(primary_key=True, verbose_name='ID задания')
    plan = models.ForeignKey(
        DailyPlan,
        on_delete=models.CASCADE,
        related_name='tasks',
        verbose_name='План'
    )
    operator = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='task_assignments',
        verbose_name='Оператор'
    )
    operator_name = models.CharField(max_length=30, verbose_name='Имя оператора (архив)')
    mixer = models.ForeignKey(
        Mixer,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tasks',
        verbose_name='Миксер'
    )
    assigned_at = models.DateTimeField(verbose_name='Время выдачи', default=timezone.now)
    started_at = models.DateTimeField(verbose_name='Время начала раздачи', null=True, blank=True)
    status = models.CharField(max_length=20, verbose_name='Статус', choices=STATUS_CHOICES, default='pending')

    class Meta:
        db_table = 'task_assignments'
        verbose_name = 'Задание оператору'
        verbose_name_plural = 'Задания операторам'
        # Несколько операторов могут быть назначены на один план, поэтому
        # уникальность — по паре (план, оператор): один оператор не может
        # получить одно и то же задание дважды, но разные операторы — могут.
        constraints = [
            models.UniqueConstraint(
                fields=['plan', 'operator'],
                name='unique_plan_operator_taskassignment',
            ),
        ]

    def __str__(self):
        return f"{self.plan} - {self.operator_name} ({self.get_status_display()})"




# ========== 8. УВЕДОМЛЕНИЯ ==========

class Notification(models.Model):
    TYPES = [
        ('new_task', 'Новое задание'),
        ('task_cancelled', 'Задание отменено'),
        ('mixer_assigned', 'Назначен миксер'),
        ('heat', 'Охота'),
        ('calving', 'Отёл'),
        ('pregnancy_check', 'Проверка стельности'),
        ('dry_off', 'Запуск (сухостой)'),
        ('abortion', 'Аборт'),
        ('vaccination_due', 'Срок вакцинации'),
        ('low_supply', 'Мало запасов'),
        ('low_feed', 'Мало корма'),
    ]

    notification_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    user = models.ForeignKey(
        'User',
        on_delete=models.CASCADE,
        related_name='notifications',
        verbose_name='Получатель'
    )
    task = models.ForeignKey(
        TaskAssignment,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notifications',
        verbose_name='Задание'
    )
    notification_type = models.CharField(max_length=20, verbose_name='Тип', choices=TYPES)
    message = models.CharField(max_length=255, verbose_name='Сообщение')
    is_read = models.BooleanField(default=False, verbose_name='Прочитано')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Создано')

    class Meta:
        db_table = 'notifications'
        verbose_name = 'Уведомление'
        verbose_name_plural = 'Уведомления'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username}: {self.message}"

# ========== 9. ОЦЕНКА ТОЧНОСТИ ОПЕРАТОРА ==========

class OperatorPerformance(models.Model):
    operator = models.OneToOneField(
        'User',
        on_delete=models.CASCADE,
        related_name='operator_performance',
        verbose_name='Оператор'
    )
    total_tasks_completed = models.IntegerField(default=0, verbose_name='Завершено заданий')
    avg_deviation_kg = models.FloatField(default=0.0, verbose_name='Среднее отклонение, кг')
    avg_deviation_pct = models.FloatField(default=0.0, verbose_name='Среднее отклонение, %')
    avg_duration_min = models.FloatField(default=0.0, verbose_name='Среднее время раздачи, мин')

    class Meta:
        db_table = 'operator_performance'
        verbose_name = 'Производительность оператора'
        verbose_name_plural = 'Производительность операторов'

    def __str__(self):
        return f"Производительность {self.operator.username}"

    @classmethod
    def recalculate_for_operator(cls, operator):
        performance, _ = cls.objects.get_or_create(operator=operator)
        tasks = TaskAssignment.objects.filter(
            operator=operator,
            status='completed'
        ).prefetch_related('dispensing_logs__feed', 'executions')

        total = tasks.count()
        if total == 0:
            performance.total_tasks_completed = 0
            performance.avg_deviation_kg = 0.0
            performance.avg_deviation_pct = 0.0
            performance.avg_duration_min = 0.0
            performance.save()
            return

        deviations_kg = []
        deviations_pct = []
        durations = []

        for task in tasks:
            logs = task.dispensing_logs.all()
            for log in logs:
                if log.planned_kg:
                    deviations_kg.append(float(log.deviation_kg))
                    deviations_pct.append(float(log.deviation_pct))

            execution = task.executions.first()
            if execution and execution.start_time and execution.end_time:
                dur = (execution.end_time - execution.start_time).total_seconds() / 60.0
                if dur >= 0:
                    durations.append(dur)

        performance.total_tasks_completed = total
        performance.avg_deviation_kg = sum(deviations_kg) / len(deviations_kg) if deviations_kg else 0.0
        performance.avg_deviation_pct = sum(deviations_pct) / len(deviations_pct) if deviations_pct else 0.0
        performance.avg_duration_min = sum(durations) / len(durations) if durations else 0.0
        performance.save()


class DispensingLog(models.Model):
    log_id = models.BigAutoField(primary_key=True, verbose_name='ID записи')
    task = models.ForeignKey(
        TaskAssignment,
        on_delete=models.CASCADE,
        related_name='dispensing_logs',
        verbose_name='Задание'
    )
    feed = models.ForeignKey(
        Feed,
        on_delete=models.RESTRICT,
        related_name='dispensing_logs',
        verbose_name='Корм'
    )
    planned_kg = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='План (кг)')
    actual_kg = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Фактически загружено (кг)')
    timestamp = models.DateTimeField(verbose_name='Время загрузки', auto_now_add=True)
    image = models.ImageField(upload_to='dispensing_images/', null=True, blank=True, verbose_name='Фото')
    video = models.FileField(upload_to='dispensing_videos/', null=True, blank=True, verbose_name='Видео')
    notes = models.TextField(verbose_name='Примечания', blank=True)
    operator_confirmed = models.BooleanField(default=False, verbose_name='Подтверждено оператором')

    # Источник фактической загрузки: ввод оператора, весовой терминал миксера
    # или ручная правка зоотехником. Позволяет отличать данные с «железа» от ручных.
    SOURCE_CHOICES = [
        ('operator', 'Оператор (мобильное приложение)'),
        ('terminal', 'Весовой терминал миксера'),
        ('manual', 'Ручная правка (зоотехник)'),
    ]
    source = models.CharField(
        max_length=10, choices=SOURCE_CHOICES, default='operator',
        verbose_name='Источник загрузки'
    )
    terminal_id = models.CharField(
        max_length=50, blank=True, verbose_name='ID весового терминала'
    )

    @property
    def deviation_kg(self):
        return self.actual_kg - self.planned_kg

    @property
    def deviation_pct(self):
        if self.planned_kg == 0:
            return 0.0
        return (self.deviation_kg / self.planned_kg) * 100

    class Meta:
        db_table = 'dispensing_log'
        verbose_name = 'Запись загрузки'
        verbose_name_plural = 'Журнал загрузки'

    def __str__(self):
        return f"{self.task.task_id}: {self.feed.feed_name} - {self.actual_kg} кг ({self.deviation_kg:+.1f})"


class FeedingExecution(models.Model):
    execution_id = models.BigAutoField(primary_key=True, verbose_name='ID исполнения')
    task = models.ForeignKey(
        TaskAssignment,
        on_delete=models.CASCADE,
        related_name='executions',
        verbose_name='Задание'
    )
    section = models.ForeignKey(
        Section,
        on_delete=models.RESTRICT,
        related_name='executions',
        verbose_name='Секция'
    )
    actual_dispensed_kg_total = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Общий вес смеси (кг)')
    start_time = models.DateTimeField(verbose_name='Начало раздачи')
    end_time = models.DateTimeField(verbose_name='Окончание раздачи')

    class Meta:
        db_table = 'feeding_execution'
        verbose_name = 'Раздача корма'
        verbose_name_plural = 'Раздачи корма'

    def __str__(self):
        duration = self.end_time - self.start_time
        return f"{self.section.section_name} - {self.actual_dispensed_kg_total} кг ({duration})"


# ========== 4. УЧЁТ ОСТАТКОВ ==========

class FeedBunkResidue(models.Model):
    residue_id = models.BigAutoField(primary_key=True, verbose_name='ID остатка')
    section = models.ForeignKey(
        Section,
        on_delete=models.CASCADE,
        related_name='bunk_residues',
        verbose_name='Секция'
    )
    date = models.DateField(verbose_name='Дата замера')
    feeding_time = models.TimeField(verbose_name='Время кормления')
    residue_kg = models.DecimalField(max_digits=8, decimal_places=1, verbose_name='Остаток смеси (кг)')
    notes = models.CharField(max_length=100, verbose_name='Причина', blank=True)
    
    class Meta:
        db_table = 'feed_bunk_residue'
        verbose_name = 'Остаток в кормушке'
        verbose_name_plural = 'Остатки в кормушках'
    
    def __str__(self):
        return f"{self.section.section_name} - {self.date} {self.feeding_time}: {self.residue_kg} кг"


# ========== 5. СКЛАД ==========

class Warehouse(models.Model):
    warehouse_id = models.AutoField(primary_key=True, verbose_name='ID склада')
    warehouse_name = models.CharField(max_length=50, verbose_name='Название склада')
    
    class Meta:
        db_table = 'warehouses'
        verbose_name = 'Склад'
        verbose_name_plural = 'Склады'
    
    def __str__(self):
        return self.warehouse_name


class FeedBatch(models.Model):
    batch_id = models.AutoField(primary_key=True, verbose_name='ID партии')
    feed = models.ForeignKey(
        Feed,
        on_delete=models.RESTRICT,
        related_name='batches',
        verbose_name='Корм'
    )
    warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.RESTRICT,
        related_name='batches',
        verbose_name='Склад'
    )
    arrival_date = models.DateField(verbose_name='Дата поступления')
    quantity_kg = models.DecimalField(max_digits=10, decimal_places=0, verbose_name='Количество (кг)')
    remaining_kg = models.DecimalField(max_digits=10, decimal_places=0, verbose_name='Остаток (кг)')
    analysis_date = models.DateField(verbose_name='Дата анализа', null=True, blank=True)
    actual_dry_matter_pct = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Фактическая влажность', null=True, blank=True)
    
    class Meta:
        db_table = 'feed_batches'
        verbose_name = 'Партия корма'
        verbose_name_plural = 'Партии кормов'
    
    def __str__(self):
        return f"{self.feed.feed_name} - {self.arrival_date} ({self.remaining_kg} кг)"


class InventoryTransaction(models.Model):
    OPERATION_CHOICES = [
        ('IN', 'Приход'),
        ('OUT', 'Списание'),
        ('LOSS', 'Потери'),
    ]
    
    transaction_id = models.BigAutoField(primary_key=True, verbose_name='ID транзакции')
    batch = models.ForeignKey(
        FeedBatch,
        on_delete=models.RESTRICT,
        related_name='transactions',
        verbose_name='Партия'
    )
    operation = models.CharField(max_length=10, verbose_name='Операция', choices=OPERATION_CHOICES)
    quantity_kg = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Количество (кг)')
    document = models.CharField(max_length=50, verbose_name='Основание', blank=True)
    timestamp = models.DateTimeField(verbose_name='Время операции', auto_now_add=True)
    
    class Meta:
        db_table = 'inventory_transaction'
        verbose_name = 'Транзакция инвентаризации'
        verbose_name_plural = 'Транзакции инвентаризации'
    
    def __str__(self):
        return f"{self.batch} - {self.operation} {self.quantity_kg} кг"


class InventoryForecast(models.Model):
    forecast_id = models.BigAutoField(primary_key=True, verbose_name='ID прогноза')
    feed = models.ForeignKey(Feed, on_delete=models.RESTRICT, related_name='forecasts', verbose_name='Корм')
    forecast_date = models.DateField(verbose_name='Дата прогноза')
    current_stock_kg = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Текущий остаток (кг)')
    daily_consumption_kg = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Средний расход (кг/день)')
    days_until_depletion = models.DecimalField(max_digits=5, decimal_places=1, verbose_name='Дней до исчерпания')
    recommended_order_kg = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Рекомендуемый заказ (кг)', null=True, blank=True)
    alert_level = models.CharField(max_length=10, choices=[
        ('ok', 'В норме'),
        ('warning', 'Предупреждение'),
        ('critical', 'Критично'),
    ], default='ok', verbose_name='Уровень тревоги')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'inventory_forecast'
        verbose_name = 'Прогноз запасов'
        verbose_name_plural = 'Прогнозы запасов'
        ordering = ['forecast_date']
    
    def __str__(self):
        return f"{self.feed.feed_name} - {self.forecast_date} ({self.alert_level})"


# ========== 6. ИНТЕГРАЦИЯ ==========

class DailyMilkProduction(models.Model):
    id = models.BigAutoField(primary_key=True, verbose_name='ID')
    group = models.ForeignKey(
        AnimalGroups,
        on_delete=models.CASCADE,
        related_name='milk_production',
        verbose_name='Группа'
    )
    date = models.DateField(verbose_name='Дата')
    total_milk_kg = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Надой по группе (кг)')
    avg_fat_pct = models.DecimalField(max_digits=4, decimal_places=2, verbose_name='Средний жир', null=True, blank=True)
    avg_protein_pct = models.DecimalField(max_digits=4, decimal_places=2, verbose_name='Средний белок', null=True, blank=True)
    
    class Meta:
        db_table = 'daily_milk_production'
        verbose_name = 'Надои за день'
        verbose_name_plural = 'Суточные надои'
    
    def __str__(self):
        return f"{self.group.group_name} - {self.date}: {self.total_milk_kg} кг"


class WeightingEvent(models.Model):
    event_id = models.BigAutoField(primary_key=True, verbose_name='ID события')
    animal = models.ForeignKey(
        Animal, on_delete=models.CASCADE, null=True, blank=True,
        related_name='weighting_events', verbose_name='Животное'
    )
    group = models.ForeignKey(
        AnimalGroups,
        on_delete=models.CASCADE,
        related_name='weighting_events',
        verbose_name='Группа'
    )
    date = models.DateField(verbose_name='Дата')
    avg_weight_kg = models.DecimalField(max_digits=6, decimal_places=1, verbose_name='Средняя масса (кг)')
    
    class Meta:
        db_table = 'weighting_events'
        verbose_name = 'Взвешивание'
        verbose_name_plural = 'Взвешивания'
    
    def __str__(self):
        return f"{self.group.group_name} - {self.date}: {self.avg_weight_kg} кг"


# ========== 7. НАСТРОЙКИ МОБИЛЬНОГО ПРИЛОЖЕНИЯ ==========
# (Одно определение – дубликат удалён)

class FeedingSettings(models.Model):
    operator = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='feeding_settings',
        verbose_name='Оператор'
    )
    weight_rounding = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0.5,
        verbose_name='Шаг округления веса'
    )
    calibration_coefficient = models.DecimalField(
        max_digits=5,
        decimal_places=3,
        default=1.0,
        verbose_name='Коэффициент калибровки'
    )
    auto_connect_scale = models.BooleanField(
        default=False,
        verbose_name='Автоподключение к весам'
    )
    
    class Meta:
        db_table = 'feeding_settings'
        verbose_name = 'Настройки кормления'
        verbose_name_plural = 'Настройки кормления'
    
    def __str__(self):
        return f"Настройки {self.operator.username}"


# ========== 8. ВОСПРОИЗВОДСТВО, ЗДОРОВЬЕ И ПРИПЛОД ==========

class BreedingEvent(models.Model):
    EVENT_TYPE_CHOICES = [
        ('heat', 'Охота'),
        ('insemination', 'Осеменение'),
        ('pregnancy_check', 'Проверка стельности'),
        ('calving', 'Отёл'),
        ('dry_off', 'Запуск (сухостой)'),
        ('abortion', 'Аборт'),
    ]

    event_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    animal = models.ForeignKey(
        Animal, on_delete=models.CASCADE, related_name='breeding_events', verbose_name='Животное'
    )
    event_type = models.CharField(max_length=20, choices=EVENT_TYPE_CHOICES, verbose_name='Тип события')
    event_date = models.DateField(verbose_name='Дата события')
    sire_id = models.CharField(max_length=20, null=True, blank=True, verbose_name='Отец (RFID/номер)')
    result = models.CharField(max_length=50, blank=True, verbose_name='Результат')
    expected_calving_date = models.DateField(verbose_name='Ожидаемая дата отёла', null=True, blank=True)
    performed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='breeding_events', verbose_name='Кто провёл'
    )
    notes = models.TextField(verbose_name='Примечания', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'breeding_events'
        verbose_name = 'Событие воспроизводства'
        verbose_name_plural = 'Воспроизводство'
        ordering = ['-event_date']

    def __str__(self):
        return f"{self.animal.animal_id}: {self.get_event_type_display()} ({self.event_date})"


class AnimalHealthRecord(models.Model):
    RECORD_TYPE_CHOICES = [
        ('treatment', 'Лечение'),
        ('vaccination', 'Вакцинация'),
        ('examination', 'Осмотр'),
        ('diagnosis', 'Диагноз'),
    ]

    record_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    animal = models.ForeignKey(
        Animal, on_delete=models.CASCADE, related_name='health_records', verbose_name='Животное'
    )
    record_type = models.CharField(max_length=20, choices=RECORD_TYPE_CHOICES, verbose_name='Тип записи')
    record_date = models.DateField(verbose_name='Дата')
    diagnosis = models.CharField(max_length=200, blank=True, verbose_name='Диагноз/название')
    medication_name = models.CharField(max_length=100, blank=True, verbose_name='Препарат (текст)')
    medication = models.ForeignKey(
        'Medication', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='health_records', verbose_name='Препарат (справочник)'
    )
    dose = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, verbose_name='Доза')
    administration_route = models.CharField(max_length=50, blank=True, verbose_name='Способ введения')
    next_due_date = models.DateField(verbose_name='Следующая дата (вакцинация)', null=True, blank=True)
    performed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='health_records', verbose_name='Кто провёл'
    )
    withdrawal_milk_end = models.DateField(verbose_name='Окончание запрета молока', null=True, blank=True)
    withdrawal_meat_end = models.DateField(verbose_name='Окончание запрета мяса', null=True, blank=True)
    notes = models.TextField(verbose_name='Примечания', blank=True)

    class Meta:
        db_table = 'animal_health_records'
        verbose_name = 'Запись здоровья'
        verbose_name_plural = 'История здоровья и вакцинации'
        ordering = ['-record_date']

    def __str__(self):
        return f"{self.animal.animal_id}: {self.get_record_type_display()} ({self.record_date})"


class CalfRecord(models.Model):
    calf = models.OneToOneField(
        Animal, on_delete=models.CASCADE, related_name='calf_record', verbose_name='Телёнок'
    )
    birth_date = models.DateField(verbose_name='Дата рождения', null=True, blank=True)
    birth_weight_kg = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True, verbose_name='Масса при рождении, кг')
    colostrum_ml = models.DecimalField(max_digits=7, decimal_places=0, null=True, blank=True, verbose_name='Молозиво, мл')
    weaning_date = models.DateField(verbose_name='Дата отъёма', null=True, blank=True)
    weaning_weight_kg = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True, verbose_name='Масса при отъёме, кг')
    status = models.CharField(max_length=20, choices=[
        ('alive', 'Жив'),
        ('sold', 'Продан'),
        ('deceased', 'Пал'),
    ], default='alive', verbose_name='Статус')
    notes = models.TextField(verbose_name='Примечания', blank=True)

    class Meta:
        db_table = 'calf_records'
        verbose_name = 'Карточка телёнка'
        verbose_name_plural = 'Телята и приплод'

    def __str__(self):
        return f"Телёнок {self.calf.animal_id}"


class IndividualMilkYield(models.Model):
    SESSION_CHOICES = [
        ('morning', 'Утро'),
        ('noon', 'Обед'),
        ('evening', 'Вечер'),
        ('daily', 'Сутки'),
    ]

    record_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    animal = models.ForeignKey(
        Animal, on_delete=models.CASCADE, related_name='milk_yields', verbose_name='Животное'
    )
    date = models.DateField(verbose_name='Дата')
    session = models.CharField(max_length=10, choices=SESSION_CHOICES, default='daily', verbose_name='Сессия доения')
    milk_kg = models.DecimalField(max_digits=7, decimal_places=1, verbose_name='Удой, кг')
    fat_pct = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, verbose_name='Жир, %')
    protein_pct = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, verbose_name='Белок, %')
    lactose_pct = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, verbose_name='Лактоза, %')
    scc = models.IntegerField(verbose_name='Соматические клетки (SCC), тыс/мл', null=True, blank=True)

    class Meta:
        db_table = 'individual_milk_yield'
        verbose_name = 'Индивидуальный удой'
        verbose_name_plural = 'Индивидуальные надои'
        ordering = ['-date']
        unique_together = ['animal', 'date', 'session']

    def __str__(self):
        return f"{self.animal.animal_id}: {self.milk_kg} кг ({self.date})"


# ========== 9. ФИНАНСЫ ==========

class MilkSale(models.Model):
    PAYMENT_CHOICES = [
        ('pending', 'Ожидает'),
        ('partial', 'Частично'),
        ('paid', 'Оплачено'),
    ]
    QUALITY_CHOICES = [
        ('premium', 'Премиум'),
        ('standard', 'Стандарт'),
        ('basic', 'Базовое'),
        ('rejected', 'Забраковано'),
    ]

    sale_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    date = models.DateField(verbose_name='Дата')
    client = models.ForeignKey(
        'Client', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='milk_sales', verbose_name='Покупатель (контрагент)'
    )
    quantity_kg = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Объём, кг')
    price_per_kg_rub = models.DecimalField(max_digits=8, decimal_places=2, verbose_name='Цена за кг, руб')
    buyer = models.CharField(max_length=100, blank=True, verbose_name='Покупатель (текст)')
    payment_status = models.CharField(max_length=10, choices=PAYMENT_CHOICES, default='pending', verbose_name='Статус оплаты')
    invoice_no = models.CharField(max_length=50, blank=True, verbose_name='Номер инвойса')
    quality_grade = models.CharField(max_length=10, choices=QUALITY_CHOICES, blank=True, verbose_name='Сорт молока')
    quality_bonus_rub = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, verbose_name='Премия за качество, руб')
    quality_penalty_rub = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, verbose_name='Штраф за качество, руб')
    notes = models.TextField(verbose_name='Примечания', blank=True)

    class Meta:
        db_table = 'milk_sales'
        verbose_name = 'Продажа молока'
        verbose_name_plural = 'Продажи молока'
        ordering = ['-date']

    @property
    def total_rub(self):
        base = self.quantity_kg * self.price_per_kg_rub
        bonus = self.quality_bonus_rub or Decimal('0')
        penalty = self.quality_penalty_rub or Decimal('0')
        return (base + bonus - penalty).quantize(Decimal('0.01'))

    def __str__(self):
        return f"Молоко {self.date}: {self.quantity_kg} кг"


class LivestockSale(models.Model):
    sale_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    animal = models.ForeignKey(
        Animal, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='livestock_sales', verbose_name='Животное'
    )
    animal_tag = models.CharField(max_length=20, verbose_name='Тег/RFID животного')
    client = models.ForeignKey(
        'Client', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='livestock_sales', verbose_name='Покупатель (контрагент)'
    )
    date = models.DateField(verbose_name='Дата')
    price_rub = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Цена, руб')
    buyer = models.CharField(max_length=100, blank=True, verbose_name='Покупатель (текст)')
    notes = models.TextField(verbose_name='Примечания', blank=True)

    class Meta:
        db_table = 'livestock_sales'
        verbose_name = 'Продажа скота'
        verbose_name_plural = 'Продажи скота'
        ordering = ['-date']

    def __str__(self):
        return f"Скот {self.animal_tag}: {self.price_rub} руб ({self.date})"


class Expense(models.Model):
    CATEGORY_CHOICES = [
        ('feed', 'Корма'),
        ('veterinary', 'Ветеринария'),
        ('labor', 'Труд/ЗП'),
        ('electricity', 'Электричество'),
        ('fuel', 'Топливо'),
        ('supplies', 'Расходники'),
        ('other', 'Прочее'),
    ]

    expense_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    date = models.DateField(verbose_name='Дата')
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, verbose_name='Категория')
    amount_rub = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Сумма, руб')
    note = models.CharField(max_length=255, blank=True, verbose_name='Основание')
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='expenses', verbose_name='Кто создал'
    )

    class Meta:
        db_table = 'expenses'
        verbose_name = 'Расход'
        verbose_name_plural = 'Расходы'
        ordering = ['-date']

    def __str__(self):
        return f"{self.get_category_display()}: {self.amount_rub} руб ({self.date})"


# ========== 10. СКЛАД (не-корма): медикаменты, расходники, оборудование ==========

class SupplyCategory(models.Model):
    name = models.CharField(max_length=50, verbose_name='Категория')
    description = models.TextField(blank=True, verbose_name='Описание')

    class Meta:
        db_table = 'supply_categories'
        verbose_name = 'Категория ТМЦ'
        verbose_name_plural = 'Категории ТМЦ'

    def __str__(self):
        return self.name


class SupplyItem(models.Model):
    item_id = models.AutoField(primary_key=True, verbose_name='ID')
    name = models.CharField(max_length=100, verbose_name='Наименование')
    category = models.ForeignKey(
        SupplyCategory, on_delete=models.RESTRICT, related_name='items', verbose_name='Категория'
    )
    unit = models.CharField(max_length=10, default='шт', verbose_name='Единица измерения')
    min_threshold = models.DecimalField(max_digits=10, decimal_places=1, null=True, blank=True, verbose_name='Мин. остаток (сигнал)')

    class Meta:
        db_table = 'supply_items'
        verbose_name = 'ТМЦ (медикамент/расходник)'
        verbose_name_plural = 'Склад ТМЦ'

    def __str__(self):
        return f"{self.name} ({self.category.name})"

    @property
    def current_quantity(self):
        total_in = self.transactions.filter(operation='IN').aggregate(Sum('quantity'))['quantity__sum'] or 0
        total_out = self.transactions.filter(operation='OUT').aggregate(Sum('quantity'))['quantity__sum'] or 0
        return float(total_in) - float(total_out)

    @property
    def is_low(self):
        if self.min_threshold is None:
            return False
        return self.current_quantity < float(self.min_threshold)


class SupplyTransaction(models.Model):
    OPERATION_CHOICES = [
        ('IN', 'Приход'),
        ('OUT', 'Списание'),
    ]

    transaction_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    item = models.ForeignKey(
        SupplyItem, on_delete=models.RESTRICT, related_name='transactions', verbose_name='ТМЦ'
    )
    operation = models.CharField(max_length=10, choices=OPERATION_CHOICES, verbose_name='Операция')
    quantity = models.DecimalField(max_digits=10, decimal_places=1, verbose_name='Количество')
    document = models.CharField(max_length=50, blank=True, verbose_name='Основание')
    timestamp = models.DateTimeField(auto_now_add=True, verbose_name='Время')

    class Meta:
        db_table = 'supply_transactions'
        verbose_name = 'Движение ТМЦ'
        verbose_name_plural = 'Движения ТМЦ'

    def __str__(self):
        return f"{self.item.name}: {self.operation} {self.quantity}"


# ========== 11. УСТРОЙСТВА (мобильные приложения) ==========

class Device(models.Model):
    device_id = models.CharField(max_length=100, verbose_name='ID устройства', unique=True)
    platform = models.CharField(max_length=20, default='android', verbose_name='Платформа')
    operator_name = models.CharField(max_length=50, blank=True, verbose_name='Оператор')
    user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='devices', verbose_name='Пользователь'
    )
    last_seen = models.DateTimeField(auto_now=True, verbose_name='Последний визит')
    registered_at = models.DateTimeField(auto_now_add=True, verbose_name='Зарегистрировано')

    class Meta:
        db_table = 'devices'
        verbose_name = 'Устройство'
        verbose_name_plural = 'Устройства'

    def __str__(self):
        return f"{self.platform} ({self.device_id}) — {self.operator_name}"


# ========== 12. ВЕТЕРИНАРНЫЕ ЗАДАНИЯ (интеграция с мобильным вет-приложением) ==========

class VeterinaryTask(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Ожидает'),
        ('in_progress', 'В процессе'),
        ('completed', 'Завершено'),
        ('cancelled', 'Отменено'),
    ]
    TASK_TYPE_CHOICES = [
        ('insemination', 'Осеменение'),
        ('vaccination', 'Вакцинация'),
        ('examination', 'Осмотр'),
        ('treatment', 'Лечение'),
        ('other', 'Другое'),
    ]

    task_id = models.AutoField(primary_key=True, verbose_name='ID задания')
    animal_tag = models.CharField(max_length=20, verbose_name='Тег/RFID животного')
    animal = models.ForeignKey(
        Animal,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='vet_tasks',
        verbose_name='Животное'
    )
    title = models.CharField(max_length=100, verbose_name='Заголовок')
    task_type = models.CharField(max_length=20, choices=TASK_TYPE_CHOICES, default='other', verbose_name='Тип')
    description = models.TextField(verbose_name='Описание', blank=True)
    due_date = models.DateTimeField(verbose_name='Срок', null=True, blank=True)
    location = models.CharField(max_length=100, verbose_name='Локация', blank=True)
    priority = models.FloatField(verbose_name='Приоритет', null=True, blank=True)
    medication_name = models.CharField(max_length=100, verbose_name='Препарат', blank=True)
    dose = models.DecimalField(max_digits=8, decimal_places=2, verbose_name='Доза', null=True, blank=True)
    administration_route = models.CharField(max_length=50, verbose_name='Способ введения', blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name='Статус')
    assigned_to = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_vet_tasks',
        verbose_name='Назначено ветеринару'
    )
    assigned_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_vet_tasks',
        verbose_name='Кто выдал'
    )
    assigned_at = models.DateTimeField(auto_now_add=True, verbose_name='Выдано')
    started_at = models.DateTimeField(null=True, blank=True, verbose_name='Начато')
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='Завершено')

    class Meta:
        db_table = 'veterinary_tasks'
        verbose_name = 'Ветеринарное задание'
        verbose_name_plural = 'Ветеринарные задания'
        ordering = ['-due_date', '-priority']

    def __str__(self):
        return f"#{self.task_id} {self.title} ({self.get_status_display()})"


class VeterinaryTaskReport(models.Model):
    RESULT_CHOICES = [
        ('success', 'Успешно'),
        ('failed', 'Неудачно'),
        ('partial', 'Частично'),
    ]

    report_id = models.BigAutoField(primary_key=True, verbose_name='ID отчёта')
    task = models.ForeignKey(
        VeterinaryTask,
        on_delete=models.CASCADE,
        related_name='reports',
        verbose_name='Задание'
    )
    performed_at = models.DateTimeField(default=timezone.now, verbose_name='Выполнено')
    medication_used = models.CharField(max_length=100, verbose_name='Препарат', blank=True)
    dose = models.DecimalField(max_digits=8, decimal_places=2, verbose_name='Доза', null=True, blank=True)
    result = models.CharField(max_length=20, choices=RESULT_CHOICES, blank=True, verbose_name='Результат')
    notes = models.TextField(verbose_name='Примечания', blank=True)
    photo = models.ImageField(upload_to='vet_reports/', null=True, blank=True, verbose_name='Фото')

    class Meta:
        db_table = 'veterinary_task_reports'
        verbose_name = 'Отчёт по ветеринарному заданию'
        verbose_name_plural = 'Отчёты по ветеринарным заданиям'

    def __str__(self):
        return f"Отчёт #{self.report_id} по заданию #{self.task.task_id}"


# ========== СПРАВОЧНИК ПРЕПАРАТОВ (сроки выведения) ==========

class Medication(models.Model):
    name = models.CharField(max_length=100, verbose_name='Препарат')
    withdrawal_milk_days = models.IntegerField(verbose_name='Срок выведения молока, дней', default=0)
    withdrawal_meat_days = models.IntegerField(verbose_name='Срок выведения мяса, дней', default=0)
    default_route = models.CharField(max_length=50, blank=True, verbose_name='Способ введения по умолчанию')

    class Meta:
        db_table = 'medications'
        verbose_name = 'Препарат'
        verbose_name_plural = 'Препараты'

    def __str__(self):
        return self.name


# ========== 13. ЛАКТАЦИИ (отдельная сущность, связывает отёл → удой → запуск) ==========

class Lactation(models.Model):
    STATUS_CHOICES = [
        ('active', 'Активна'),
        ('dry', 'Сухостой'),
        ('completed', 'Завершена'),
    ]
    CALF_GENDER_CHOICES = [
        ('male', 'Бык'),
        ('female', 'Тёлка'),
        ('unknown', 'Неизвестно'),
    ]

    lactation_id = models.AutoField(primary_key=True, verbose_name='ID лактации')
    animal = models.ForeignKey(
        Animal, on_delete=models.CASCADE, related_name='lactations', verbose_name='Животное'
    )
    lactation_number = models.IntegerField(verbose_name='Номер лактации', default=1)
    calving_date = models.DateField(verbose_name='Дата отёла (начало лактации)')
    dry_off_date = models.DateField(verbose_name='Дата запуска (сухостоя)', null=True, blank=True)
    expected_calving_date = models.DateField(verbose_name='Ожидаемая дата следующего отёла', null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active', verbose_name='Статус')
    calf_gender = models.CharField(max_length=10, choices=CALF_GENDER_CHOICES, blank=True, verbose_name='Пол телёнка')
    dystocia = models.BooleanField(default=False, verbose_name='Сложные роды')
    peak_yield_kg = models.DecimalField(max_digits=7, decimal_places=1, null=True, blank=True, verbose_name='Пиковый удой, кг')
    peak_date = models.DateField(verbose_name='Дата пика удоя', null=True, blank=True)

    class Meta:
        db_table = 'lactations'
        verbose_name = 'Лактация'
        verbose_name_plural = 'Лактации'
        ordering = ['-calving_date']

    def __str__(self):
        return f"{self.animal.animal_id}: лактация #{self.lactation_number} ({self.calving_date})"

    @property
    def days_in_milk(self):
        if self.status == 'completed' and self.dry_off_date:
            return (self.dry_off_date - self.calving_date).days
        if self.dry_off_date:
            return (self.dry_off_date - self.calving_date).days
        from datetime import date
        return (date.today() - self.calving_date).days


# ========== 14. КОНТРОЛЬНОЕ ДОЕНИЕ (DHI / test-day) ==========

class MilkTestDay(models.Model):
    record_id = models.BigAutoField(primary_key=True, verbose_name='ID')
    animal = models.ForeignKey(
        Animal, on_delete=models.CASCADE, related_name='test_days', verbose_name='Животное'
    )
    lactation = models.ForeignKey(
        Lactation, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='test_days', verbose_name='Лактация'
    )
    test_date = models.DateField(verbose_name='Дата контрольного доения')
    milk_kg = models.DecimalField(max_digits=7, decimal_places=1, verbose_name='Удой за сутки, кг')
    fat_pct = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, verbose_name='Жир, %')
    protein_pct = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, verbose_name='Белок, %')
    lactose_pct = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, verbose_name='Лактоза, %')
    scc = models.IntegerField(verbose_name='SCC, тыс/мл', null=True, blank=True)

    class Meta:
        db_table = 'milk_test_days'
        verbose_name = 'Контрольное доение (DHI)'
        verbose_name_plural = 'Контрольные доения (DHI)'
        ordering = ['-test_date']

    def __str__(self):
        return f"{self.animal.animal_id}: DHI {self.test_date} ({self.milk_kg} кг)"


# ========== 15. КОНТРАГЕНТЫ (поставщики и покупатели) ==========

class Supplier(models.Model):
    supplier_id = models.AutoField(primary_key=True, verbose_name='ID поставщика')
    name = models.CharField(max_length=100, verbose_name='Наименование')
    contact_person = models.CharField(max_length=100, blank=True, verbose_name='Контактное лицо')
    phone = models.CharField(max_length=20, blank=True, verbose_name='Телефон')
    email = models.CharField(max_length=100, blank=True, verbose_name='Email')
    note = models.TextField(verbose_name='Примечания', blank=True)

    class Meta:
        db_table = 'suppliers'
        verbose_name = 'Поставщик'
        verbose_name_plural = 'Поставщики'

    def __str__(self):
        return self.name


class Client(models.Model):
    CLIENT_TYPE_CHOICES = [
        ('person', 'Физлицо'),
        ('company', 'Компания'),
    ]

    client_id = models.AutoField(primary_key=True, verbose_name='ID покупателя')
    name = models.CharField(max_length=100, verbose_name='Наименование')
    client_type = models.CharField(max_length=10, choices=CLIENT_TYPE_CHOICES, default='company', verbose_name='Тип')
    contact_person = models.CharField(max_length=100, blank=True, verbose_name='Контактное лицо')
    phone = models.CharField(max_length=20, blank=True, verbose_name='Телефон')
    email = models.CharField(max_length=100, blank=True, verbose_name='Email')
    note = models.TextField(verbose_name='Примечания', blank=True)

    class Meta:
        db_table = 'clients'
        verbose_name = 'Покупатель'
        verbose_name_plural = 'Покупатели'

    def __str__(self):
        return self.name


# ========== 16. ИСТОРИЯ ПЕРЕМЕЩЕНИЙ ЖИВОТНЫХ ==========

class AnimalMove(models.Model):
    move_id = models.BigAutoField(primary_key=True, verbose_name='ID перемещения')
    animal = models.ForeignKey(
        Animal, on_delete=models.CASCADE, related_name='moves', verbose_name='Животное'
    )
    from_section = models.ForeignKey(
        Section, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='moves_from', verbose_name='Из секции'
    )
    to_section = models.ForeignKey(
        Section, on_delete=models.RESTRICT, related_name='moves_to', verbose_name='В секцию'
    )
    move_date = models.DateField(verbose_name='Дата перемещения', auto_now_add=True)
    reason = models.CharField(max_length=100, verbose_name='Причина', blank=True)

    class Meta:
        db_table = 'animal_moves'
        verbose_name = 'Перемещение животного'
        verbose_name_plural = 'Перемещения животных'
        ordering = ['-move_date']

    def __str__(self):
        return f"{self.animal.animal_id}: {self.from_section.section_name if self.from_section else '—'} → {self.to_section.section_name}"


# ========== 17. КОНФИГУРАЦИЯ ФЕРМЫ (стандартные константы) ==========

class FarmConfig(models.Model):
    config_id = models.AutoField(primary_key=True, verbose_name='ID')
    farm_name = models.CharField(max_length=100, verbose_name='Название фермы', blank=True)
    default_lactation_length_days = models.IntegerField(verbose_name='Длина лактации, дней', default=305)
    dry_period_length_days = models.IntegerField(verbose_name='Сухостой, дней', default=60)
    voluntary_waiting_period_days = models.IntegerField(verbose_name='Вольный период (VWP), дней', default=45)
    gestation_length_days = models.IntegerField(verbose_name='Гестация, дней', default=283)
    heat_detection_interval_days = models.IntegerField(verbose_name='Интервал охоты, дней', default=21)
    scc_threshold = models.IntegerField(verbose_name='Порог SCC, тыс/мл', default=200)
    milk_unit = models.CharField(max_length=5, verbose_name='Единица молока', default='kg')
    default_milk_price_rub = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, verbose_name='Базовая цена молока, руб/кг')

    # ---- Интеграция с весовым терминалом миксера (опционально, как БалансПро) ----
    mixer_terminal_enabled = models.BooleanField(
        default=False, verbose_name='Интеграция с весовым терминалом миксера'
    )
    mixer_terminal_api_token = models.CharField(
        max_length=128, blank=True, verbose_name='Токен весового терминала'
    )
    mixer_terminal_auto_complete = models.BooleanField(
        default=False, verbose_name='Завершать задание по данным терминала'
    )

    class Meta:
        db_table = 'farm_config'
        verbose_name = 'Конфигурация фермы'
        verbose_name_plural = 'Конфигурация фермы'

    def __str__(self):
        return self.farm_name or 'Конфигурация фермы'

    @classmethod
    def get_active(cls):
        obj, _ = cls.objects.get_or_create(config_id=1)
        return obj


# ========== 18. ОЧЕРЕДЬ ОТЧЁТОВ (офлайн-синхронизация мобильного приложения) ==========
# Мобильное приложение оператора при отсутствии связи ставит отчёты о кормораздаче
# в локальную очередь и выгружает их пакетом при появлении интернета. Каждый отчёт
# снабжается клиентским UUID (client_report_id) для гарантии идемпотентности:
# повторная отправка того же отчёта не создаёт дубликатов.

class QueuedFeedingReport(models.Model):
    STATUS_CHOICES = [
        ('pending', 'В очереди'),
        ('done', 'Обработан'),
        ('error', 'Ошибка'),
    ]

    client_report_id = models.CharField(
        max_length=64, unique=True, verbose_name='ID отчёта (клиент)'
    )
    task = models.ForeignKey(
        TaskAssignment, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='queued_reports', verbose_name='Задание'
    )
    operator = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='queued_reports', verbose_name='Оператор'
    )
    payload = models.JSONField(verbose_name='Полезная нагрузка отчёта')
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default='pending',
        verbose_name='Статус обработки'
    )
    error = models.TextField(blank=True, verbose_name='Текст ошибки')
    processed_at = models.DateTimeField(null=True, blank=True, verbose_name='Обработано')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Создано')

    class Meta:
        db_table = 'queued_feeding_reports'
        verbose_name = 'Очередь отчётов (офлайн)'
        verbose_name_plural = 'Очередь отчётов (офлайн)'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.client_report_id} ({self.get_status_display()})"