from django.db.models.signals import post_save, post_delete, pre_save
from django.dispatch import receiver
from datetime import timedelta, date
from decimal import Decimal

from .models import (
    TaskAssignment, Notification, Mixer, VeterinaryTask, Animal,
    BreedingEvent, AnimalHealthRecord, SupplyTransaction, User, Lactation,
    FarmConfig, Medication, FeedBatch, InventoryTransaction, InventoryForecast, Feed,
    IndividualMilkYield, MilkTestDay, AnimalMove, RecipeIngredient, DailyPlan,
    AnimalGroups,
)
from django.db.models import Q


@receiver(post_save, sender=VeterinaryTask)
def link_animal_by_tag(sender, instance, **kwargs):
    if instance.animal_tag and (not instance.animal_id or not instance.animal or instance.animal.animal_id != instance.animal_tag):
        animal = Animal.objects.filter(animal_id=instance.animal_tag).first()
        if animal and animal.animal_id != instance.animal_id:
            instance.animal = animal
            instance.save(update_fields=['animal'])


@receiver(post_save, sender=AnimalHealthRecord)
def health_record_withdrawal(sender, instance, **kwargs):
    """Автоматически считает сроки выведения (withdrawal) из справочника препарата."""
    if not instance.medication:
        return
    updates = {}
    if instance.medication.withdrawal_milk_days and not instance.withdrawal_milk_end:
        updates['withdrawal_milk_end'] = instance.record_date + timedelta(days=instance.medication.withdrawal_milk_days)
    if instance.medication.withdrawal_meat_days and not instance.withdrawal_meat_end:
        updates['withdrawal_meat_end'] = instance.record_date + timedelta(days=instance.medication.withdrawal_meat_days)
    if updates:
        AnimalHealthRecord.objects.filter(pk=instance.pk).update(**updates)


def _update_lactation_peak(animal, milk_kg, record_date):
    lactation = Lactation.objects.filter(
        animal=animal, status='active', dry_off_date__isnull=True
    ).first()
    if lactation and (lactation.peak_yield_kg is None or milk_kg > lactation.peak_yield_kg):
        lactation.peak_yield_kg = milk_kg
        lactation.peak_date = record_date
        lactation.save(update_fields=['peak_yield_kg', 'peak_date'])


def _record_date(instance):
    """Дата удоя: поле 'date' (IndividualMilkYield) либо 'test_date' (MilkTestDay)."""
    return getattr(instance, 'date', None) or getattr(instance, 'test_date', None)


@receiver(post_save, sender=IndividualMilkYield)
@receiver(post_save, sender=MilkTestDay)
def update_lactation_peak(sender, instance, **kwargs):
    _update_lactation_peak(instance.animal, instance.milk_kg, _record_date(instance))


@receiver(post_save, sender=InventoryTransaction)
def recompute_feed_forecast(sender, instance, created, **kwargs):
    if not getattr(instance, 'batch_id', None):
        return
    batch = instance.batch
    if not batch:
        return

    if created:
        if instance.operation == 'OUT':
            batch.remaining_kg = max(Decimal('0'), batch.remaining_kg - instance.quantity_kg)
            batch.save(update_fields=['remaining_kg'])
        elif instance.operation == 'IN':
            batch.remaining_kg = batch.remaining_kg + instance.quantity_kg
            batch.save(update_fields=['remaining_kg'])
        elif instance.operation == 'LOSS':
            batch.remaining_kg = max(Decimal('0'), batch.remaining_kg - instance.quantity_kg)
            batch.save(update_fields=['remaining_kg'])
    else:
        old = InventoryTransaction.objects.filter(pk=instance.pk).first()
        if old:
            if old.operation == instance.operation:
                delta = instance.quantity_kg - old.quantity_kg
                if instance.operation in ('OUT', 'LOSS'):
                    batch.remaining_kg = max(Decimal('0'), batch.remaining_kg - delta)
                elif instance.operation == 'IN':
                    batch.remaining_kg = batch.remaining_kg + delta
                batch.save(update_fields=['remaining_kg'])
            else:
                if old.operation == 'IN':
                    batch.remaining_kg = max(Decimal('0'), batch.remaining_kg - old.quantity_kg)
                elif old.operation in ('OUT', 'LOSS'):
                    batch.remaining_kg = batch.remaining_kg + old.quantity_kg
                if instance.operation == 'IN':
                    batch.remaining_kg = batch.remaining_kg + instance.quantity_kg
                elif instance.operation in ('OUT', 'LOSS'):
                    batch.remaining_kg = max(Decimal('0'), batch.remaining_kg - instance.quantity_kg)
                batch.save(update_fields=['remaining_kg'])

    feed = batch.feed
    from django.db.models import Sum
    from datetime import timedelta, date
    today = date.today()
    week_ago = today - timedelta(days=7)
    agg = InventoryTransaction.objects.filter(
        batch__feed=feed, operation__in=['OUT', 'LOSS'], timestamp__gte=week_ago
    ).aggregate(total_out=Sum('quantity_kg'))
    total_out = agg['total_out'] or 0
    daily = (float(total_out) / 7) if total_out else 0.0
    current = FeedBatch.objects.filter(feed=feed).aggregate(s=Sum('remaining_kg'))['s'] or 0
    days = int(float(current) / daily) if daily else 9999
    recommended = max(0.0, daily * 14 - float(current)) if daily else 0.0
    level = 'ok'
    if days <= 3:
        level = 'critical'
    elif days <= 7:
        level = 'warning'
    InventoryForecast.objects.update_or_create(
        feed=feed,
        forecast_date=today,
        defaults={
            'current_stock_kg': current,
            'daily_consumption_kg': daily,
            'days_until_depletion': days,
            'recommended_order_kg': recommended,
            'alert_level': level,
        },
    )


@receiver(post_save, sender=TaskAssignment)
def create_notification_and_reserve_mixer(sender, instance, created, **kwargs):
    if not created:
        return
    
    operator = instance.operator
    if operator:
        Notification.objects.create(
            user=operator,
            task=instance,
            notification_type='new_task',
            message=f"Новое задание #{instance.task_id}: {instance.plan.recipe.recipe_name} на {instance.plan.date}.",
        )

    mixer = instance.mixer
    if mixer:
        # Не перезаписываем резерв, уже удерживаемый ДРУГИМ заданием:
        # иначе исходное задание навсегда «потеряет» миксер и не сможет
        # стартовать (StartFeedingTaskView блокирует старт при
        # mixer.reserved_by_task_id != task.task_id).
        if mixer.reserved_by_task_id and mixer.reserved_by_task_id != instance.task_id:
            return
        time_target = None
        if instance.plan and instance.plan.schedule and instance.plan.schedule.time_of_day:
            from datetime import datetime, timedelta
            from django.utils import timezone
            time_target = timezone.make_aware(
                datetime.combine(instance.plan.date, instance.plan.schedule.time_of_day)
            )
            time_target += timedelta(hours=4)
        mixer.is_reserved = True
        mixer.reserved_until = time_target
        mixer.reserved_by_task = instance
        mixer.save(update_fields=['is_reserved', 'reserved_until', 'reserved_by_task'])


@receiver(post_save, sender=TaskAssignment)
def release_mixer_on_completion(sender, instance, **kwargs):
    if instance.status not in ('completed', 'cancelled'):
        return
    
    mixer = instance.mixer
    if not mixer:
        return
    other_active = TaskAssignment.objects.filter(
        mixer=mixer, status__in=['pending', 'in_progress']
    ).exclude(pk=instance.pk).exists()
    if other_active:
        return
    mixer.is_reserved = False
    mixer.reserved_until = None
    mixer.reserved_by_task = None
    mixer.save(update_fields=['is_reserved', 'reserved_until', 'reserved_by_task'])


@receiver(post_delete, sender=TaskAssignment)
def release_mixer_on_delete(sender, instance, **kwargs):
    mixer = instance.mixer
    if not mixer:
        return
    other_active = TaskAssignment.objects.filter(
        mixer=mixer, status__in=['pending', 'in_progress']
    ).exists()
    if other_active:
        return
    mixer.is_reserved = False
    mixer.reserved_until = None
    mixer.reserved_by_task = None
    mixer.save(update_fields=['is_reserved', 'reserved_until', 'reserved_by_task'])


@receiver([post_save, post_delete], sender=RecipeIngredient)
def recipe_ingredient_changed(sender, instance, **kwargs):
    """Пересчёт ингредиентов планов при изменении состава рецепта.

    Изменение рецепта (добавление/удаление ингредиента или
    правка kg_per_head_per_day) пересчитывает plan_ingredients у всех
    будущих планов на этот рецепт. Завершённые/отменённые задания
    не трогаем, но если у плана есть активные pending/in_progress задачи —
    пересчитываем, даже если есть и завершённые."""
    recipe = instance.recipe
    if not recipe:
        return
    today = date.today()
    plans = (
        DailyPlan.objects
        .filter(recipe=recipe, date__gte=today)
        .filter(Q(tasks__status__in=['pending', 'in_progress']) | Q(tasks__isnull=True))
        .distinct()
    )
    for plan in plans:
        plan.calculate_ingredients()


@receiver(post_save, sender=User)
def sync_task_operator_name(sender, instance, **kwargs):
    """Архивное имя оператора в заданиях должно отражать текущее имя пользователя."""
    new_name = instance.get_full_name() or instance.username
    TaskAssignment.objects.filter(operator=instance).exclude(
        operator_name=new_name
    ).update(operator_name=new_name)


@receiver(post_save, sender=BreedingEvent)
def breeding_event_notifications(sender, instance, created, **kwargs):
    if not created:
        return

    animal = instance.animal
    new_lact = None
    recipients = list(User.objects.filter(role__in=['zootechnician', 'veterinarian']))
    if not recipients:
        recipients = list(User.objects.filter(is_staff=True))

    label_map = {
        'heat': ('heat', 'Охота'),
        'calving': ('calving', 'Отёл'),
        'pregnancy_check': ('pregnancy_check', 'Проверка стельности'),
        'dry_off': ('dry_off', 'Запуск (сухостой)'),
        'abortion': ('abortion', 'Аборт'),
    }
    ntype, label = label_map.get(instance.event_type, (None, None))
    if ntype:
        for u in recipients:
            Notification.objects.create(
                user=u,
                notification_type=ntype,
                message=f"{label}: {animal.animal_id} ({instance.event_date}).",
            )

    # Обновляем статус воспроизводства животного
    updates = {}
    cfg = FarmConfig.get_active()
    gestation = cfg.gestation_length_days or 283
    if instance.event_type == 'heat':
        updates['pregnancy_status'] = 'heat'
    elif instance.event_type == 'insemination':
        # Статус подтверждается при pregnancy_check; ожидаемая дата отёла
        # считается от даты осеменения (event_date + гестация).
        if instance.expected_calving_date:
            updates['expected_calving_date'] = instance.expected_calving_date
        else:
            updates['expected_calving_date'] = instance.event_date + timedelta(days=gestation)
    elif instance.event_type == 'pregnancy_check':
        updates['pregnancy_status'] = 'pregnant'
        if instance.expected_calving_date:
            updates['expected_calving_date'] = instance.expected_calving_date
        else:
            updates['expected_calving_date'] = instance.event_date + timedelta(days=gestation)
    if instance.event_type == 'calving':
        new_lact = (animal.lactation_number or 0) + 1
        updates['pregnancy_status'] = 'lactating'
        updates['lactation_number'] = new_lact
        updates['last_calving_date'] = instance.event_date
        updates['expected_calving_date'] = None
    elif instance.event_type == 'dry_off':
        updates['pregnancy_status'] = 'dry'
    elif instance.event_type == 'abortion':
        updates['pregnancy_status'] = 'open'
        updates['expected_calving_date'] = None
    if updates:
        Animal.objects.filter(pk=animal.pk).update(**updates)

    # Лактации
    if instance.event_type == 'calving':
        # Завершаем предыдущую активную лактацию и открываем новую
        Lactation.objects.filter(animal=animal, status='active').update(status='completed')
        Lactation.objects.create(
            animal=animal,
            lactation_number=new_lact,
            calving_date=instance.event_date,
            calf_gender='unknown',
        )
    elif instance.event_type == 'dry_off':
        # Закрываем открытую лактацию
        Lactation.objects.filter(animal=animal, dry_off_date__isnull=True).update(
            dry_off_date=instance.event_date, status='dry'
        )


@receiver(post_save, sender=AnimalHealthRecord)
def health_record_notifications(sender, instance, created, **kwargs):
    if not created:
        return

    if instance.next_due_date:
        recipients = list(User.objects.filter(role__in=['zootechnician', 'veterinarian']))
        if not recipients:
            recipients = list(User.objects.filter(is_staff=True))
        for u in recipients:
            Notification.objects.create(
                user=u,
                notification_type='vaccination_due',
                message=f"Срок вакцинации/обработки: {instance.animal.animal_id} — {instance.diagnosis or instance.medication_name} до {instance.next_due_date}.",
            )


@receiver(post_save, sender=SupplyTransaction)
def supply_low_stock_notification(sender, instance, created, **kwargs):
    if not created or instance.operation != 'OUT':
        return

    item = instance.item
    if item.min_threshold is not None and item.is_low:
        recipients = list(User.objects.filter(role__in=['zootechnician', 'operator']))
        if not recipients:
            recipients = list(User.objects.filter(is_staff=True))
        for u in recipients:
            Notification.objects.create(
                user=u,
                notification_type='low_supply',
                message=f"Заканчивается запас ТМЦ: {item.name} (остаток {item.current_quantity} {item.unit}, мин. {item.min_threshold}).",
            )


@receiver(post_save, sender=AnimalMove)
def move_animal_section(sender, instance, created, **kwargs):
    """Перемещение животного между секциями: обновляем его текущую секцию."""
    if not created:
        return
    if instance.animal_id and instance.to_section_id:
        Animal.objects.filter(pk=instance.animal_id).update(section=instance.to_section)


def _recalc_group_head_count(group_id):
    if not group_id:
        return
    group = AnimalGroups.objects.filter(pk=group_id).first()
    if not group:
        return
    group.head_count = Animal.objects.filter(
        group_id=group_id, status='active'
    ).count()
    group.save(update_fields=['head_count'])


@receiver(pre_save, sender=Animal)
def _animal_group_before(sender, instance, **kwargs):
    """Запоминаем предыдущую группу, чтобы пересчитать обе при смене.

    Лишний SQL-запрос делаем только когда поле group действительно
    фигурирует в сохраняемом наборе полей (update_fields), либо когда
    сохраняется весь объект. При точечной правке несвязанных полей
    (например, update_fields=['weight_kg']) запрос не выполняется."""
    update_fields = kwargs.get('update_fields')
    if update_fields is not None and 'group_id' not in update_fields:
        instance._prev_group_id = None
        return
    if instance.pk:
        instance._prev_group_id = Animal.objects.filter(
            pk=instance.pk
        ).values_list('group_id', flat=True).first()
    else:
        instance._prev_group_id = None


@receiver(post_save, sender=Animal)
def _sync_group_head_count(sender, instance, **kwargs):
    affected = set()
    prev = getattr(instance, '_prev_group_id', None)
    if prev:
        affected.add(prev)
    if instance.group_id:
        affected.add(instance.group_id)
    for gid in affected:
        _recalc_group_head_count(gid)


@receiver(post_delete, sender=Animal)
def _sync_group_head_count_on_delete(sender, instance, **kwargs):
    _recalc_group_head_count(instance.group_id)
