# -*- coding: utf-8 -*-
r"""
Тесты ядра AgroBovis (вариант Б): юнит-тесты бизнес-логики, API-тесты
и smoke-тесты HTML-страниц зоотехника.
Запуск:  venv\Scripts\python.exe manage.py test core
"""
from datetime import date, time
from decimal import Decimal

from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from rest_framework.test import APITestCase, APIClient
from rest_framework.authtoken.models import Token

from core.models import (
    User, AnimalGroups, Section, Animal, Feed, Mixer, Recipe, RecipeIngredient,
    FeedingSchedule, DailyPlan, PlanIngredient, TaskAssignment, DispensingLog,
    FeedingExecution, SupplyCategory, SupplyItem, SupplyTransaction,
    OperatorPerformance, VeterinaryTask,
)


def make_user(username, role='operator', password='pass123'):
    u = User.objects.create_user(username=username, role=role, is_active=True)
    if password:
        u.set_password(password)
        u.save()
    return u


class ModelLogicTests(TestCase):
    def setUp(self):
        self.group = AnimalGroups.objects.create(group_name='Дойные', head_count=150)
        self.section = Section.objects.create(section_name='Корпус А', capacity=80,
                                              current_group=self.group)
        self.feed1 = Feed.objects.create(feed_name='Силос', feed_type='silage',
                                         price_per_kg_rub=Decimal('5.00'))
        self.feed2 = Feed.objects.create(feed_name='Комбикорм', feed_type='concentrate',
                                         price_per_kg_rub=Decimal('20.00'))
        self.recipe = Recipe.objects.create(recipe_name='Рацион1', author='Зоо',
                                            mixing_time_min=4.0)
        self.recipe.target_groups.add(self.group)
        RecipeIngredient.objects.create(recipe=self.recipe, feed=self.feed1,
                                        kg_per_head_per_day=Decimal('10.0'))
        RecipeIngredient.objects.create(recipe=self.recipe, feed=self.feed2,
                                        kg_per_head_per_day=Decimal('2.0'))
        self.schedule = FeedingSchedule.objects.create(section=self.section,
                                                       recipe=self.recipe,
                                                       time_of_day=time(8, 0),
                                                       multiplier=Decimal('1.0'))
        self.mixer = Mixer.objects.create(mixer_name='Миксер-1', capacity_kg=4000)

    def test_recipe_cost_per_head(self):
        # 10*5 + 2*20 = 50 + 40 = 90
        self.assertEqual(self.recipe.cost_per_head_rub, Decimal('90.00'))

    def test_dailyplan_calculate_ingredients(self):
        plan = DailyPlan.objects.create(date=date.today(), schedule=self.schedule,
                                        section=self.section, recipe=self.recipe,
                                        head_count=10, mixer=self.mixer)
        plan.calculate_ingredients()
        ings = {pi.feed_id: float(pi.planned_kg_per_mix)
                for pi in plan.plan_ingredients.all()}
        # 10 голов * 10 кг * 1.0
        self.assertAlmostEqual(ings[self.feed1.feed_id], 100.0)
        self.assertAlmostEqual(ings[self.feed2.feed_id], 20.0)

    def test_dailyplan_cost_and_total(self):
        plan = DailyPlan.objects.create(date=date.today(), schedule=self.schedule,
                                        section=self.section, recipe=self.recipe,
                                        head_count=10, mixer=self.mixer)
        plan.calculate_ingredients()
        # 100*5 + 20*20 = 500 + 400 = 900
        self.assertEqual(plan.cost_per_mix_rub, Decimal('900.00'))
        self.assertAlmostEqual(plan.total_planned_kg, 120.0)

    def test_dispensing_deviation(self):
        plan = DailyPlan.objects.create(date=date.today(), schedule=self.schedule,
                                        section=self.section, recipe=self.recipe,
                                        head_count=1)
        plan.calculate_ingredients()
        log = DispensingLog.objects.create(
            task=TaskAssignment.objects.create(plan=plan, operator_name='Тест'),
            feed=self.feed1, planned_kg=Decimal('100.0'), actual_kg=Decimal('110.0'))
        self.assertEqual(log.deviation_kg, Decimal('10.0'))
        self.assertAlmostEqual(log.deviation_pct, 10.0)

    def test_supplyitem_quantity_is_low(self):
        cat = SupplyCategory.objects.create(name='Медикаменты')
        item = SupplyItem.objects.create(name='Премикс', category=cat,
                                         min_threshold=Decimal('10.0'))
        SupplyTransaction.objects.create(item=item, operation='IN', quantity=Decimal('5.0'))
        SupplyTransaction.objects.create(item=item, operation='OUT', quantity=Decimal('2.0'))
        self.assertAlmostEqual(item.current_quantity, 3.0)
        self.assertTrue(item.is_low)

    def test_operator_performance_recalculate(self):
        operator = make_user('op_perf', role='operator')
        plan = DailyPlan.objects.create(date=date.today(), schedule=self.schedule,
                                        section=self.section, recipe=self.recipe,
                                        head_count=1)
        plan.calculate_ingredients()
        task = TaskAssignment.objects.create(plan=plan, operator=operator,
                                             operator_name='Оп', status='completed')
        DispensingLog.objects.create(task=task, feed=self.feed1,
                                     planned_kg=Decimal('100.0'),
                                     actual_kg=Decimal('105.0'))
        now = timezone.now()
        FeedingExecution.objects.create(task=task, section=self.section,
                                        actual_dispensed_kg_total=Decimal('105.0'),
                                        start_time=now, end_time=now)
        OperatorPerformance.recalculate_for_operator(operator)
        perf = OperatorPerformance.objects.get(operator=operator)
        self.assertEqual(perf.total_tasks_completed, 1)
        self.assertAlmostEqual(perf.avg_deviation_kg, 5.0)


class APITests(APITestCase):
    def setUp(self):
        self.operator = make_user('op_api', role='operator')
        self.vet = make_user('vet_api', role='veterinarian')
        self.zootech = make_user('zt_api', role='zootechnician')
        self.op_token = Token.objects.create(user=self.operator)
        self.vet_token = Token.objects.create(user=self.vet)
        self.zt_token = Token.objects.create(user=self.zootech)

        self.group = AnimalGroups.objects.create(group_name='Г', head_count=10)
        self.section = Section.objects.create(section_name='С', capacity=80,
                                              current_group=self.group)
        self.feed = Feed.objects.create(feed_name='Силос', feed_type='silage',
                                        price_per_kg_rub=Decimal('5.00'))
        self.recipe = Recipe.objects.create(recipe_name='Р', author='З')
        self.recipe.target_groups.add(self.group)
        RecipeIngredient.objects.create(recipe=self.recipe, feed=self.feed,
                                        kg_per_head_per_day=Decimal('10.0'))
        self.schedule = FeedingSchedule.objects.create(section=self.section,
                                                       recipe=self.recipe,
                                                       time_of_day=time(8, 0))
        self.mixer = Mixer.objects.create(mixer_name='М', capacity_kg=4000)
        self.plan = DailyPlan.objects.create(date=date.today(), schedule=self.schedule,
                                             section=self.section, recipe=self.recipe,
                                             head_count=10, mixer=self.mixer)
        self.plan.calculate_ingredients()
        self.task = TaskAssignment.objects.create(plan=self.plan, operator=self.operator,
                                                  operator_name='Оп', status='pending')

    def test_zoo_index_allow_any(self):
        resp = self.client.get('/zoo/')
        self.assertEqual(resp.status_code, 200)

    def test_recipe_list_requires_auth(self):
        # IsAuthenticated без кредов возвращает 401 или 403 — оба означают защиту
        self.assertIn(self.client.get('/zoo/recipes/').status_code, (401, 403))
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.op_token.key}')
        self.assertEqual(self.client.get('/zoo/recipes/').status_code, 200)

    def test_operator_plans_filtered_by_operator(self):
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.op_token.key}')
        resp = self.client.get('/api/operator/plans/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['count'], 1)

    def test_dashboard_bearer_auth(self):
        self.assertEqual(self.client.get('/api/dashboard/active-tasks/').status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.zt_token.key}')
        self.assertEqual(self.client.get('/api/dashboard/active-tasks/').status_code, 200)

    def test_vet_auth_and_tasks(self):
        resp = self.client.post('/api/vet/auth/',
                                {'username': 'vet_api', 'password': 'pass123'},
                                format='json')
        self.assertEqual(resp.status_code, 200)
        vet_token = resp.json()['token']
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {vet_token}')
        self.assertEqual(self.client.get('/api/vet/tasks/').status_code, 200)

    def test_task_report_flow(self):
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.op_token.key}')
        start = self.client.post(f'/api/operator/task/{self.task.task_id}/start/')
        self.assertEqual(start.status_code, 200)
        report = self.client.post(
            f'/api/operator/task/{self.task.task_id}/report/',
            {'distributed_kg': 100,
             'component_loads': [{'feed_id': self.feed.feed_id, 'actual_kg': 105}]},
            format='json')
        self.assertEqual(report.status_code, 201)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, 'completed')


class PageTests(TestCase):
    """Smoke-тест HTML-страниц зоотехника (вариант Б, через test Client)."""
    urls = [
        'dashboard', 'recipes', 'schedule', 'plans', 'feeding', 'feed_consumption',
        'veterinary', 'zootechnician', 'tasks', 'reports', 'groups', 'breeding',
        'health', 'calves', 'milk_yields', 'finance', 'supplies',
    ]

    def setUp(self):
        zt = make_user('zt_page', role='zootechnician')
        self.client = Client()
        self.client.force_login(zt)

    def test_pages_render_200(self):
        for name in self.urls:
            with self.subTest(page=name):
                resp = self.client.get(reverse(name))
                self.assertEqual(resp.status_code, 200)

    def test_global_search(self):
        resp = self.client.get(reverse('global_search') + '?q=тест')
        self.assertEqual(resp.status_code, 200)


class MultiOperatorAssignmentTests(TestCase):
    """Несколько операторов могут быть назначены на один план."""

    def setUp(self):
        self.group = AnimalGroups.objects.create(group_name='Г', head_count=10)
        self.section = Section.objects.create(section_name='С', capacity=80,
                                              current_group=self.group)
        self.feed = Feed.objects.create(feed_name='Силос', feed_type='silage',
                                         price_per_kg_rub=Decimal('5.00'))
        self.recipe = Recipe.objects.create(recipe_name='Р', author='З')
        self.recipe.target_groups.add(self.group)
        RecipeIngredient.objects.create(recipe=self.recipe, feed=self.feed,
                                         kg_per_head_per_day=Decimal('10.0'))
        self.schedule = FeedingSchedule.objects.create(section=self.section,
                                                        recipe=self.recipe,
                                                        time_of_day=time(8, 0))
        self.mixer = Mixer.objects.create(mixer_name='М', capacity_kg=4000)
        self.plan = DailyPlan.objects.create(date=date.today(), schedule=self.schedule,
                                             section=self.section, recipe=self.recipe,
                                             head_count=10, mixer=self.mixer)
        self.plan.calculate_ingredients()
        self.op1 = make_user('op_multi_1', role='operator')
        self.op2 = make_user('op_multi_2', role='operator')

    def test_two_operators_on_same_plan(self):
        t1 = TaskAssignment.objects.create(plan=self.plan, operator=self.op1,
                                            operator_name='Оп1', status='pending')
        # Второй оператор на тот же план — должно быть разрешено.
        t2 = TaskAssignment.objects.create(plan=self.plan, operator=self.op2,
                                            operator_name='Оп2', status='pending')
        self.assertEqual(t1.plan_id, t2.plan_id)
        self.assertNotEqual(t1.operator_id, t2.operator_id)

    def test_same_operator_twice_blocked(self):
        TaskAssignment.objects.create(plan=self.plan, operator=self.op1,
                                       operator_name='Оп1', status='pending')
        with self.assertRaises(Exception):
            TaskAssignment.objects.create(plan=self.plan, operator=self.op1,
                                          operator_name='Оп1', status='pending')

    def test_mixer_released_only_when_no_other_active(self):
        # Два задания на один миксер; завершение первого не снимает резерв,
        # пока второе ещё активно.
        t1 = TaskAssignment.objects.create(plan=self.plan, operator=self.op1,
                                            operator_name='Оп1', mixer=self.mixer,
                                            status='pending')
        t2 = TaskAssignment.objects.create(plan=self.plan, operator=self.op2,
                                            operator_name='Оп2', mixer=self.mixer,
                                            status='pending')
        self.mixer.refresh_from_db()
        self.assertTrue(self.mixer.is_reserved)
        # Завершаем только первое задание.
        t1.status = 'completed'
        t1.save()
        self.mixer.refresh_from_db()
        self.assertTrue(self.mixer.is_reserved)  # второе ещё активно
        t2.status = 'completed'
        t2.save()
        self.mixer.refresh_from_db()
        self.assertFalse(self.mixer.is_reserved)  # теперь резерв снят
