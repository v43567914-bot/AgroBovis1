"""Seed E2E: зоотехник создаёт задание оператору в AgroBovis1.

Создаёт: зоотехника (автор), оператора (tablet_id == username), секцию с
группой, корма, рецепт с ингредиентами, расписание, ежедневный план с
ингредиентами плана, миксер и назначение задания оператору (status=pending).

Идемпотентно: перед созданием удаляет предыдущие E2E-объекты.
"""
import os
import django
from datetime import date, time

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from decimal import Decimal
from core.models import (
    User, AnimalGroups, Section, Feed, Recipe, RecipeIngredient,
    FeedingSchedule, DailyPlan, Mixer, TaskAssignment,
)

# Очистка предыдущих E2E-данных (порядок с учётом FK/RESTRICT)
TaskAssignment.objects.filter(operator_name='E2E Operator').delete()
DailyPlan.objects.filter(recipe__recipe_name='E2E Рацион').delete()
FeedingSchedule.objects.filter(section__section_name='Секция E2E').delete()
Section.objects.filter(section_name='Секция E2E').delete()
Recipe.objects.filter(recipe_name='E2E Рацион').delete()
Feed.objects.filter(feed_name__in=['E2E Комбикорм', 'E2E Сено', 'E2E Шрот']).delete()
User.objects.filter(username__in=['operator1', 'zootech1']).delete()

# 1) Зоотехник — автор задания
zoo, _ = User.objects.get_or_create(username='zootech1', defaults={'role': 'zootechnician'})
zoo.role = 'zootechnician'
zoo.set_password('zoo123')
zoo.save()

# 2) Оператор — tablet_id в приложении равен username
op, _ = User.objects.get_or_create(username='operator1', defaults={'role': 'operator'})
op.role = 'operator'
op.set_password('op123')
op.save()

# 3) Группа + секция
group = AnimalGroups.objects.create(group_name='Группа E2E', head_count=50, species='КРС')
section = Section.objects.create(section_name='Секция E2E', capacity=100, current_group=group)

# 4) Корма
f1 = Feed.objects.create(feed_name='E2E Комбикорм', feed_type='concentrate')
f2 = Feed.objects.create(feed_name='E2E Сено', feed_type='hay')
f3 = Feed.objects.create(feed_name='E2E Шрот', feed_type='other')

# 5) Рецепт + ингредиенты (кг на голову в сутки)
recipe = Recipe.objects.create(recipe_name='E2E Рацион', author='zootech1', mixing_time_min=Decimal('3.0'))
RecipeIngredient.objects.create(recipe=recipe, feed=f1, kg_per_head_per_day=Decimal('2.0'))
RecipeIngredient.objects.create(recipe=recipe, feed=f2, kg_per_head_per_day=Decimal('1.0'))
RecipeIngredient.objects.create(recipe=recipe, feed=f3, kg_per_head_per_day=Decimal('0.5'))

# 6) Расписание кормления
sched = FeedingSchedule.objects.create(section=section, recipe=recipe, time_of_day=time(8, 0))

# 7) Ежедневный план (50 голов * норма)
plan = DailyPlan.objects.create(date=date(2026, 7, 13), schedule=sched, section=section,
                                recipe=recipe, head_count=50)
plan.calculate_ingredients()  # создаёт PlanIngredient: 100 / 50 / 25 кг

# 8) Миксер (большая вместимость, чтобы пройти проверку capacity)
mixer = Mixer.objects.create(mixer_name='E2E Миксер', capacity_kg=Decimal('5000'))

# 9) Задание оператору (зоотехник «создал» его)
task = TaskAssignment.objects.create(plan=plan, operator=op, operator_name='E2E Operator',
                                     mixer=mixer, status='pending')

comps = list(plan.plan_ingredients.values('feed_id', 'planned_kg_per_mix'))
print('Seeded OK:')
print('  zootechnician :', zoo.username, '(role=%s)' % zoo.role)
print('  operator      :', op.username, '(role=%s)' % op.role)
print('  section       :', section.section_name, '| group:', group.group_name)
print('  recipe        :', recipe.recipe_name, '| mixing_time_min:', recipe.mixing_time_min)
print('  daily_plan    :', plan.plan_id, '| head_count:', plan.head_count)
print('  components     :', [(c['feed_id'], float(c['planned_kg_per_mix'])) for c in comps])
print('  TASK_ID       :', task.task_id, '| status:', task.status)
