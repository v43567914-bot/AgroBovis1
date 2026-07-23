# -*- coding: utf-8 -*-
"""Демо-наполнение БД: 200 коров, рационы, надои, воспроизводство, склад, финансы."""
import random
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from django.contrib.auth import get_user_model

from core.models import (
    AnimalGroups, Section, Animal, Feed, Mixer, Recipe, RecipeIngredient,
    FeedingSchedule, DailyPlan, TaskAssignment, DispensingLog, FeedingExecution,
    DailyMilkProduction, IndividualMilkYield, WeightingEvent, BreedingEvent,
    AnimalHealthRecord, CalfRecord, FeedBunkResidue, Warehouse, FeedBatch,
    InventoryTransaction, InventoryForecast, MilkSale, LivestockSale, Expense,
    SupplyCategory, SupplyItem, SupplyTransaction, VeterinaryTask,
    VeterinaryTaskReport, Medication, FarmConfig, OperatorPerformance,
)

U = get_user_model()
random.seed(42)
TODAY = timezone.localdate()
print("TODAY:", TODAY)

# ---------- Пользователи ----------
operator, _ = U.objects.get_or_create(username='operator1', defaults={
    'role': 'operator', 'is_staff': False, 'is_active': True,
    'first_name': 'Иван', 'last_name': 'Операторов'})
operator.set_password('operator123'); operator.save()
vet, _ = U.objects.get_or_create(username='vet1', defaults={
    'role': 'veterinarian', 'is_staff': False, 'is_active': True,
    'first_name': 'Пётр', 'last_name': 'Ветеринаров'})
vet.set_password('vet123'); vet.save()

# ---------- Справочник кормов ----------
feeds_data = [
    ('Силос кукурузный', 'silage', 'кг', 28.0, 35.0, 10.5, 8.2, 45.0, 0.6, 0.25, 4.5, 12.0, 7.0, 'premium'),
    ('Сено люцерновое', 'hay', 'кг', 85.0, 12.0, 9.2, 18.0, 40.0, 1.4, 0.8, 2.0, 9.0, 40.0, 'standard'),
    ('Комбикорм Энергетик', 'concentrate', 'кг', 88.0, 12.0, 12.5, 11.0, 42.0, 1.1, 0.9, 3.5, 14.0, 35.0, 'premium'),
    ('Премикс Минеральный', 'premix', 'кг', 92.0, 2.0, 0.0, 0.0, 30.0, 12.0, 9.0, 0.0, 6.0, 120.0, 'standard'),
    ('Зелёная масса', 'fresh_grass', 'кг', 20.0, 70.0, 2.8, 4.0, 38.0, 0.5, 0.3, 1.5, 5.0, 4.0, 'basic'),
    ('Свекла кормовая', 'root_crops', 'кг', 14.0, 80.0, 3.0, 1.0, 36.0, 0.4, 0.2, 1.0, 4.0, 6.0, 'basic'),
]
feeds = {}
for name, ftype, unit, dm, mois, me, cp, ndf, ca, p, ash, fat, price, q in feeds_data:
    f = Feed.objects.filter(feed_name=name).first()
    if not f:
        f = Feed.objects.create(feed_name=name, feed_type=ftype, unit=unit, dry_matter_pct=dm,
            moisture_pct=mois, me_mj_per_kg=me, crude_protein_g_kg=cp, nfd_pct=ndf, ca_g_kg=ca,
            p_g_kg=p, ash_pct=ash, fat_pct=fat, price_per_kg_rub=price, quality_grade=q)
    feeds[name] = f
print("FEEDS:", len(feeds))

# ---------- Группы и секции (200 голов) ----------
groups = {}
grp_defs = [('Дойное стадо', 'КРС', 150), ('Сухостой', 'КРС', 20)]
for gname, species, hc in grp_defs:
    g, _ = AnimalGroups.objects.get_or_create(group_name=gname, defaults={
        'species': species, 'head_count': hc, 'avg_weight_kg': 620.0,
        'avg_milk_kg': 26.0, 'avg_daily_gain_g': 900})
    groups[gname] = g

sections = {}
sec_defs = [('Корпус А', 80), ('Корпус Б', 80), ('Корпус В', 60)]
for sname, cap in sec_defs:
    s, _ = Section.objects.get_or_create(section_name=sname, defaults={'capacity': cap})
    sections[sname] = s
# привязка секций к группам
sections['Корпус А'].current_group = groups['Дойное стадо']; sections['Корпус А'].save()
sections['Корпус Б'].current_group = groups['Дойное стадо']; sections['Корпус Б'].save()
sections['Корпус В'].current_group = groups['Сухостой']; sections['Корпус В'].save()

# ---------- Миксеры ----------
mixer1, _ = Mixer.objects.get_or_create(mixer_name='Миксер-1', defaults={'capacity_kg': 4000, 'is_active': True})
mixer2, _ = Mixer.objects.get_or_create(mixer_name='Миксер-2', defaults={'capacity_kg': 2500, 'is_active': True})

# ---------- Рецепты ----------
recipe_lac, _ = Recipe.objects.get_or_create(recipe_name='Рацион дойного стада', defaults={
    'author': 'Зоотехник', 'mixing_time_min': 4.0})
recipe_lac.target_groups.set([groups['Дойное стадо']])
recipe_dry, _ = Recipe.objects.get_or_create(recipe_name='Рацион сухостоя', defaults={
    'author': 'Зоотехник', 'mixing_time_min': 3.0})
recipe_dry.target_groups.set([groups['Сухостой']])

ri_lac = [('Силос кукурузный', 22.0), ('Сено люцерновое', 4.0), ('Комбикорм Энергетик', 9.0), ('Премикс Минеральный', 0.4)]
for fname, kg in ri_lac:
    RecipeIngredient.objects.get_or_create(recipe=recipe_lac, feed=feeds[fname], defaults={'kg_per_head_per_day': kg})
ri_dry = [('Сено люцерновое', 6.0), ('Силос кукурузный', 10.0), ('Комбикорм Энергетик', 3.0), ('Премикс Минеральный', 0.3)]
for fname, kg in ri_dry:
    RecipeIngredient.objects.get_or_create(recipe=recipe_dry, feed=feeds[fname], defaults={'kg_per_head_per_day': kg})

# ---------- Расписания ----------
sched_morning, _ = FeedingSchedule.objects.get_or_create(section=sections['Корпус А'], recipe=recipe_lac,
    defaults={'time_of_day': timezone.datetime(2026,1,1,6,0).time(), 'multiplier': 1.0})
sched_evening, _ = FeedingSchedule.objects.get_or_create(section=sections['Корпус Б'], recipe=recipe_lac,
    defaults={'time_of_day': timezone.datetime(2026,1,1,18,0).time(), 'multiplier': 0.5})
sched_dry, _ = FeedingSchedule.objects.get_or_create(section=sections['Корпус В'], recipe=recipe_dry,
    defaults={'time_of_day': timezone.datetime(2026,1,1,9,0).time(), 'multiplier': 1.0})

# ---------- Животные (200) ----------
sex_by_group = {'Дойное стадо': 'cow', 'Сухостой': 'cow'}
preg_by_group = {'Дойное стадо': 'lactating', 'Сухостой': 'dry'}
animals = []
idx = 1
for gname, grp in groups.items():
    sex = sex_by_group[gname]
    base_preg = preg_by_group[gname]
    for _ in range(grp.head_count):
        aid = f"C{idx:04d}"
        dim = random.randint(5, 300) if gname == 'Дойное стадо' else random.randint(0, 60)
        lcd = TODAY - timedelta(days=dim)
        animals.append(Animal(
            animal_id=aid, group=grp, section=sections['Корпус А'] if gname == 'Дойное стадо' else (sections['Корпус В'] if gname == 'Сухостой' else sections['Корпус Б']),
            sex=sex, birth_date=TODAY - timedelta(days=random.randint(700, 1500)),
            arrival_date=TODAY - timedelta(days=random.randint(100, 600)),
            status='active', lactation_number=random.randint(1, 4),
            last_calving_date=lcd, pregnancy_status=base_preg,
            weight_kg=Decimal(str(random.randint(520, 720))), breed='Голштин'))
        idx += 1
Animal.objects.bulk_create(animals)
print("ANIMALS:", Animal.objects.count())

# привязка телят к части животных
calf_animals = random.sample(list(Animal.objects.filter(group=groups['Дойное стадо'])), 40)
for a in calf_animals:
    CalfRecord.objects.get_or_create(calf=a, defaults={
        'birth_date': a.last_calving_date, 'birth_weight_kg': Decimal(str(random.randint(35, 45))),
        'colostrum_ml': Decimal(str(random.randint(2000, 4000))), 'status': 'alive'})

# ---------- Ежедневные планы сегодня + задания ----------
def make_plan_and_task(schedule, head, mixer, status, days_ago=None):
    d = TODAY if days_ago is None else TODAY - timedelta(days=days_ago)
    plan = DailyPlan.objects.create(date=d, schedule=schedule, section=schedule.section,
                                    recipe=schedule.recipe, head_count=head, mixer=mixer)
    plan.calculate_ingredients()
    task = TaskAssignment.objects.create(plan=plan, operator=operator, operator_name=operator.username,
                                         mixer=mixer, status=status)
    if status == 'completed':
        start = timezone.make_aware(timezone.datetime.combine(d, timezone.datetime(2026, 1, 1, 7, 0).time())) \
            + timedelta(hours=random.randint(0, 10))
        total = 0.0
        for pi in plan.plan_ingredients.all():
            planned = float(pi.planned_kg_per_mix)
            actual = round(planned * (1 + random.uniform(-0.05, 0.05)), 1)
            total += actual
            log = DispensingLog.objects.create(task=task, feed=pi.feed,
                                               planned_kg=Decimal(str(planned)), actual_kg=Decimal(str(actual)))
            log.timestamp = start
            log.save(update_fields=['timestamp'])
        FeedingExecution.objects.create(task=task, section=plan.section,
                                        actual_dispensed_kg_total=Decimal(str(round(total, 1))),
                                        start_time=start, end_time=start + timedelta(minutes=random.randint(20, 50)))
    return task

make_plan_and_task(sched_morning, groups['Дойное стадо'].head_count, mixer1, 'completed')
make_plan_and_task(sched_evening, groups['Дойное стадо'].head_count, mixer2, 'completed')
make_plan_and_task(sched_dry, groups['Сухостой'].head_count, mixer1, 'completed')
# исторические выполненные задания за 6 дней (для графиков 7 дней)
hist_specs = [(sched_morning, groups['Дойное стадо'].head_count, mixer1),
              (sched_evening, groups['Дойное стадо'].head_count, mixer2),
              (sched_dry, groups['Сухостой'].head_count, mixer1)]
for d_ago in range(2, 7):
    for sch, hc, mx in hist_specs:
        make_plan_and_task(sch, hc, mx, 'completed', days_ago=d_ago)
# завтрашние (ожидающие) + просроченное
make_plan_and_task(sched_morning, groups['Дойное стадо'].head_count, mixer1, 'pending', days_ago=-1)
t_over = make_plan_and_task(sched_morning, groups['Дойное стадо'].head_count, mixer2, 'pending', days_ago=1)
t_over.assigned_at = timezone.now() - timedelta(days=3); t_over.save()

OperatorPerformance.recalculate_for_operator(operator)

# ---------- Надои по группам за 7 дней ----------
milk_rows = []
for gname, grp in groups.items():
    if gname == 'Дойное стадо':
        for i in range(7):
            d = TODAY - timedelta(days=i)
            base = grp.head_count * 26.0
            milk_rows.append(DailyMilkProduction(group=grp, date=d,
                total_milk_kg=Decimal(str(round(base * random.uniform(0.92, 1.05), 1))),
                avg_fat_pct=Decimal(str(round(random.uniform(3.6, 4.1), 2))),
                avg_protein_pct=Decimal(str(round(random.uniform(3.0, 3.4), 2)))))
DailyMilkProduction.objects.bulk_create(milk_rows)

# ---------- Индивидуальные удои (лактационная кривая + качество) ----------
lac_cows = list(Animal.objects.filter(group=groups['Дойное стадо']))
yield_rows = []
for cow in lac_cows:
    dim = (TODAY - cow.last_calving_date).days
    peak = random.uniform(30, 40)
    for i in range(30):
        d = TODAY - timedelta(days=i)
        age = (d - cow.last_calving_date).days
        if age < 0:
            continue
        # лактационная кривая: пик ~60 день, спад
        y = peak * (1 - 0.0025 * age) * random.uniform(0.9, 1.05)
        y = max(y, 8.0)
        scc = random.randint(80, 250)
        if random.random() < 0.05:
            scc = random.randint(300, 800)
        yield_rows.append(IndividualMilkYield(
            animal=cow, date=d, session='daily',
            milk_kg=Decimal(str(round(y, 1))),
            fat_pct=Decimal(str(round(random.uniform(3.5, 4.2), 2))),
            protein_pct=Decimal(str(round(random.uniform(3.0, 3.6), 2))),
            scc=scc))
# батчами
step = 500
for i in range(0, len(yield_rows), step):
    IndividualMilkYield.objects.bulk_create(yield_rows[i:i+step])
print("IND MILK ROWS:", IndividualMilkYield.objects.count())

# ---------- Взвешивания ----------
for gname, grp in groups.items():
    WeightingEvent.objects.create(group=grp, date=TODAY - timedelta(days=random.randint(1, 10)),
                                  avg_weight_kg=Decimal(str(random.randint(540, 700))))

# ---------- Воспроизводство ----------
lac_list = list(Animal.objects.filter(group=groups['Дойное стадо']))
for cow in random.sample(lac_list, 30):
    et = random.choice(['heat', 'insemination', 'pregnancy_check', 'calving', 'dry_off'])
    ed = TODAY - timedelta(days=random.randint(1, 60))
    BreedingEvent.objects.create(animal=cow, event_type=et, event_date=ed,
                                 result='OK', performed_by=vet,
                                 expected_calving_date=(ed + timedelta(days=283)) if et in ('insemination','pregnancy_check') else None)

# ---------- Здоровье ----------
med, _ = Medication.objects.get_or_create(name='Бициллин-5', defaults={'withdrawal_milk_days': 7, 'withdrawal_meat_days': 14, 'default_route': 'ВМ'})
for cow in random.sample(lac_list, 15):
    AnimalHealthRecord.objects.create(animal=cow, record_type=random.choice(['treatment','vaccination','examination']),
        record_date=TODAY - timedelta(days=random.randint(1, 30)), diagnosis='Профилактика',
        medication=med, dose=Decimal('10.0'), administration_route='ВМ',
        performed_by=vet, next_due_date=TODAY + timedelta(days=random.randint(10, 40)))

# ---------- Остатки в кормушках ----------
for s in sections.values():
    FeedBunkResidue.objects.create(section=s, date=TODAY - timedelta(days=random.randint(0, 3)),
        feeding_time=timezone.datetime(2026,1,1,8,0).time(),
        residue_kg=Decimal(str(round(random.uniform(2, 15), 1))), notes='')

# ---------- Склад кормов + транзакции (тестируем списание) ----------
wh, _ = Warehouse.objects.get_or_create(warehouse_name='Основной склад')
def add_batch(feed, qty, remaining):
    b = FeedBatch.objects.create(feed=feed, warehouse=wh, arrival_date=TODAY - timedelta(days=random.randint(10, 60)),
                                 quantity_kg=Decimal(qty), remaining_kg=Decimal(remaining),
                                 analysis_date=TODAY - timedelta(days=5))
    return b
batches = []
batches.append(add_batch(feeds['Силос кукурузный'], '5000', '3200'))
batches.append(add_batch(feeds['Сено люцерновое'], '2000', '80'))   # <100 -> сток-алерт
batches.append(add_batch(feeds['Комбикорм Энергетик'], '3000', '2100'))
batches.append(add_batch(feeds['Премикс Минеральный'], '500', '300'))
# расход за неделю (OUT -> сигнал уменьшает remaining_kg)
for b in batches:
    for i in range(5):
        InventoryTransaction.objects.create(batch=b, operation='OUT',
            quantity_kg=Decimal(str(random.randint(50, 200))), document='Расход на кормление')

# ---------- Финансы ----------
for i in range(30):
    d = TODAY - timedelta(days=i)
    MilkSale.objects.create(date=d, quantity_kg=Decimal(str(round(groups['Дойное стадо'].head_count * 26.0 * random.uniform(0.9,1.05), 1))),
        price_per_kg_rub=Decimal('35.00'), buyer='Молокозавод ОАО', payment_status=random.choice(['paid','partial','pending']),
        quality_grade='premium')
for cat in ['feed','veterinary','labor','electricity','fuel']:
    Expense.objects.create(date=TODAY - timedelta(days=random.randint(1, 30)), category=cat,
        amount_rub=Decimal(str(round(random.uniform(5000, 60000), 2))), note='Демо расход', created_by=vet)
LivestockSale.objects.create(animal=None, animal_tag='C0200', date=TODAY - timedelta(days=10),
    price_rub=Decimal('95000.00'), buyer='Соседнее хозяйство')

# ---------- ТМЦ (не-корма) ----------
sc, _ = SupplyCategory.objects.get_or_create(name='Ветпрепараты')
si, _ = SupplyItem.objects.get_or_create(name='Шприц 10 мл', defaults={'category': sc, 'unit': 'шт', 'min_threshold': Decimal('20')})
SupplyTransaction.objects.create(item=si, operation='IN', quantity=Decimal('50'), document='Закупка')
SupplyTransaction.objects.create(item=si, operation='OUT', quantity=Decimal('35'), document='Использовано')

# ---------- Ветеринарные задания (моб. приложение) ----------
vt = VeterinaryTask.objects.create(animal_tag='C0001', animal=Animal.objects.filter(animal_id='C0001').first(),
    title='Осеменение', task_type='insemination', description='Плановое', due_date=timezone.now() + timedelta(days=1),
    location='Корпус А', priority=1.0, medication_name='Спермадоза', assigned_to=vet, assigned_by=vet)
VeterinaryTaskReport.objects.create(task=vt, medication_used='Спермадоза', dose=Decimal('1.0'),
    result='success', notes='Выполнено', performed_at=timezone.now())

# ---------- Конфиг фермы ----------
cfg = FarmConfig.get_active()
cfg.default_milk_price_rub = Decimal('35.00')
cfg.farm_name = 'Агро-Бовис (демо)'
cfg.save()

print("SEED DONE")
print("Animals:", Animal.objects.count(), "| Plans:", DailyPlan.objects.count(),
      "| DispensingLogs:", DispensingLog.objects.count(), "| MilkYields:", IndividualMilkYield.objects.count(),
      "| MilkSales:", MilkSale.objects.count())
