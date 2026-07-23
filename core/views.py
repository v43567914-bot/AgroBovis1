from django.shortcuts import render, redirect
from django.urls import reverse
from django.http import HttpResponseForbidden, JsonResponse
from django.contrib import messages
from django.db.models import Sum, Q, Count, F, Avg
from django.db import transaction, IntegrityError
from django.utils import timezone
from datetime import datetime, date, timedelta
from django.views.generic import TemplateView, View
from django.views.decorators.cache import cache_page
from django.utils.decorators import method_decorator
from django.contrib.auth import get_user_model
from django.contrib.auth import logout as auth_logout
from django.contrib.auth import login as auth_login
from django.contrib.auth.mixins import AccessMixin
from django.contrib.auth.views import redirect_to_login
from django.conf import settings
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.core.cache import cache

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.permissions import BasePermission
from rest_framework.authentication import TokenAuthentication
from rest_framework.throttling import AnonRateThrottle


class LoginRateThrottle(AnonRateThrottle):
    """Ограничение числа попыток логина/получения токена (по IP)."""
    scope = 'login'
from rest_framework import generics, mixins
from rest_framework.pagination import PageNumberPagination


class RolePermission(BasePermission):
    """Доступ только для перечисленных ролей (плюс staff/admin)."""
    allowed_roles = []

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_staff or user.role == 'admin':
            return True
        return user.role in self.allowed_roles


class VetPermission(RolePermission):
    allowed_roles = ['veterinarian']


class OperatorPermission(RolePermission):
    allowed_roles = ['operator']


class ZootechnicianRequiredMixin(AccessMixin):
    """Веб-консоль (дашборд и управление фермой) доступна только зоотехнику и админу/staff.
    Оператор и ветеринар работают через мобильные приложения (API), а не через веб.
    В режиме DEBUG (разработка) вход выполняется автоматически под зоотехником — без логина/пароля.
    Админка (/admin/) остаётся отдельной и защищённой своей авторизацией."""
    def dispatch(self, request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            if getattr(settings, 'DEBUG', False):
                # Режим разработки: заходим без логина/пароля под зоотехником.
                # is_staff=False — чтобы этот "авто-пользователь" не пустил в /admin/.
                zt = User.objects.filter(role='zootechnician').first()
                if not zt:
                    zt = User.objects.create_user(
                        username='dev_zootechnician',
                        role='zootechnician',
                        is_staff=False,
                        is_active=True,
                    )
                auth_login(request, zt)
                request.user = zt
                return super().dispatch(request, *args, **kwargs)
            return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
        if user.is_staff or getattr(user, 'role', None) in ('zootechnician', 'admin'):
            return super().dispatch(request, *args, **kwargs)
        return HttpResponseForbidden(
            "Доступ к панели управления разрешён только зоотехнику."
        )


from decimal import Decimal, InvalidOperation
from django.utils.dateparse import parse_datetime, parse_date
import base64
import binascii
import uuid
from django.core.files.base import ContentFile
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.authtoken.models import Token
from rest_framework import status

from .models import (
    AnimalGroups, Section, Animal, Feed, Mixer, Recipe, RecipeIngredient,
    FeedingSchedule, DailyPlan, PlanIngredient, TaskAssignment, Notification,
    OperatorPerformance, DispensingLog, FeedingExecution, FeedBunkResidue,
    Warehouse, FeedBatch, InventoryTransaction, InventoryForecast,
    DailyMilkProduction, WeightingEvent, FeedingSettings,
    BreedingEvent, AnimalHealthRecord, CalfRecord, IndividualMilkYield,
    MilkSale, LivestockSale, Expense, SupplyCategory, SupplyItem,
    SupplyTransaction, Device, VeterinaryTask, VeterinaryTaskReport,
    Medication, Lactation, MilkTestDay, Supplier, Client, AnimalMove,
    FarmConfig, QueuedFeedingReport,
)
from .serializers import (
    FeedingSettingsSerializer,
    RecipeSerializer,
    DailyPlanSerializer,
    DispensingLogSerializer,
    FeedingExecutionSerializer,
    VeterinaryTaskSerializer,
    BreedingEventSerializer,
    AnimalHealthRecordSerializer,
    CalfRecordSerializer,
    IndividualMilkYieldSerializer,
    MilkSaleSerializer,
    LivestockSaleSerializer,
    ExpenseSerializer,
    SupplyCategorySerializer,
    SupplyItemSerializer,
    SupplyTransactionSerializer,
    LactationSerializer,
    MilkTestDaySerializer,
    SupplierSerializer,
    ClientSerializer,
    AnimalMoveSerializer,
    FarmConfigSerializer,
    MedicationSerializer,
)

User = get_user_model()


def serialize_notification(n):
    """Единое представление уведомления для API и дашборда."""
    return {
        'id': n.notification_id,
        'type': n.notification_type,
        'message': n.message,
        'is_read': n.is_read,
        'created_at': n.created_at.isoformat(),
        'task_id': n.task.task_id if n.task else None,
    }


def compute_task_metrics(task):
    """Общий расчёт план/факт/отклонений по завершённому заданию.

    Используется и в API (ReportsView), и в HTML-отчётах (ReportsPageView).
    Возвращает execution, планово-фактические суммы (float), отклонения и
    построчный список dispensing-логов."""
    execution = task.executions.first()
    planned_total = task.plan.plan_ingredients.aggregate(
        total=Sum('planned_kg_per_mix'))['total'] or 0
    actual_total = float(execution.actual_dispensed_kg_total) if execution else None

    deviation_kg = None
    deviation_pct = None
    if actual_total is not None and planned_total:
        deviation_kg = actual_total - float(planned_total)
        deviation_pct = (deviation_kg / float(planned_total)) * 100

    logs_data = []
    for log in task.dispensing_logs.all():
        logs_data.append({
            'feed': log.feed.feed_name,
            'planned_kg': float(log.planned_kg),
            'actual_kg': float(log.actual_kg),
            'deviation_kg': float(log.actual_kg - log.planned_kg),
            'deviation_pct': ((log.actual_kg - log.planned_kg) / log.planned_kg * 100) if log.planned_kg else 0,
        })

    return {
        'execution': execution,
        'planned_total': float(planned_total),
        'actual_total': actual_total,
        'deviation_kg': deviation_kg,
        'deviation_pct': deviation_pct,
        'logs_data': logs_data,
    }


def decode_base64_file(data):
    """Декодирует data-URL (например, 'data:image/jpeg;base64,....') в ContentFile.

    Используется офлайн-синхронизацией, когда мобильное приложение шлёт
    фото/видео в виде base64 внутри JSON. Возвращает None при отсутствии/ошибке."""
    if not data:
        return None
    if isinstance(data, str) and ';base64,' in data:
        header, b64 = data.split(';base64,', 1)
        if 'image/png' in header:
            ext = 'png'
        elif 'image/jpeg' in header:
            ext = 'jpg'
        elif 'video/mp4' in header:
            ext = 'mp4'
        else:
            ext = 'bin'
    else:
        b64 = data
        ext = 'bin'
    try:
        decoded = base64.b64decode(b64)
    except (binascii.Error, ValueError, TypeError):
        return None
    if not decoded:
        return None
    return ContentFile(decoded, name=f'{uuid.uuid4().hex}.{ext}')


def process_task_report(task, data, user=None, image=None, video=None,
                        source='operator', operator_confirmed=False,
                        complete=True, terminal_id=''):
    """Общая обработка отчёта о кормораздаче по заданию.

    Единая логика план/факт/отклонения используется:
      * одиночным эндпоинтом оператора (TaskReportView),
      * пакетной офлайн-синхронизацией (OfflineReportSyncView),
      * весовым терминалом миксера (MixerTerminalLoadView).

    Аргументы:
      user            — оператор (для проверки владения заданием); None для терминала.
      source          — источник загрузки ('operator'/'terminal'/'manual').
      complete        — завершать ли задание и создавать FeedingExecution.
      terminal_id     — идентификатор весового терминала.

    Возвращает dict с результатом. Выбрасывает ValueError/PermissionError при ошибках."""
    if user is not None:
        if not task.operator or task.operator_id != user.id:
            raise PermissionError('Задание не принадлежит вам')

    # Проверка статуса перенесена внутрь транзакции (с блокировкой строки),
    # чтобы два параллельных отчёта (Оператор + Погрузчик) не создали дубль.

    component_loads = data.get('component_loads') or []
    distributed_kg = data.get('distributed_kg', 0)
    total_actual_kg = 0.0
    for comp in component_loads:
        try:
            total_actual_kg += float(comp.get('actual_kg', 0))
        except (TypeError, ValueError):
            pass
    if total_actual_kg == 0 and distributed_kg:
        try:
            total_actual_kg = float(distributed_kg)
        except (TypeError, ValueError):
            total_actual_kg = 0.0

    mixer = task.mixer
    if mixer and mixer.capacity_kg and total_actual_kg > float(mixer.capacity_kg):
        raise ValueError(
            f'Общий вес ({total_actual_kg} кг) превышает Capacity миксера ({mixer.capacity_kg} кг)'
        )

    planned_by_feed = {
        pi.feed_id: pi.planned_kg_per_mix
        for pi in task.plan.plan_ingredients.select_related('feed').all()
    }

    with transaction.atomic():
        # Блокируем строку задания, чтобы параллельные отчёты (Оператор и
        # Погрузчик) не создали дубли DispensingLog/FeedingExecution.
        task = TaskAssignment.objects.select_for_update().get(pk=task.pk)
        if task.status == 'completed':
            # Идемпотентность: повторный отчёт по уже завершённому заданию
            # не считается ошибкой — возвращаем успех без создания дублей.
            return {'success': True, 'report_id': task.task_id, 'completed': True, 'already_completed': True}
        if task.status not in ('pending', 'in_progress'):
            raise ValueError(
                f'Задание уже {dict(TaskAssignment.STATUS_CHOICES).get(task.status, task.status)}'
            )

        for comp in component_loads:
            feed_id = comp.get('feed_id') or comp.get('ingredient_id')
            ingredient_name = comp.get('ingredient_name') or comp.get('ingredientName')
            raw = comp.get('actual_kg')
            try:
                actual_kg = float(raw) if raw is not None else 0.0
            except (TypeError, ValueError):
                actual_kg = 0.0
            try:
                if feed_id and isinstance(feed_id, (int, str)):
                    feed = Feed.objects.get(feed_id=int(feed_id))
                elif ingredient_name:
                    name = str(ingredient_name)
                    # Точное совпадение в приоритете; иначе — первое по подстроке.
                    # icontains может вернуть несколько записей (MultipleObjectsReturned),
                    # поэтому берём .first() вместо .get(), чтобы не терять данные молча.
                    feed = (
                        Feed.objects.filter(feed_name__iexact=name).first()
                        or Feed.objects.filter(feed_name__icontains=name).first()
                    )
                    if not feed:
                        continue
                else:
                    continue
                planned_kg = planned_by_feed.get(feed.feed_id, 0)
                DispensingLog.objects.create(
                    task=task,
                    feed=feed,
                    planned_kg=planned_kg,
                    actual_kg=actual_kg,
                    image=image,
                    video=video,
                    source=source,
                    operator_confirmed=operator_confirmed,
                    terminal_id=terminal_id,
                )
            except (Feed.DoesNotExist, ValueError, TypeError, IntegrityError):
                continue

        if not complete:
            return {'success': True, 'report_id': task.task_id, 'completed': False}

        # Если старт не фиксировался на клиенте, ставим время начала = времени
        # отчёта, чтобы длительность раздачи считалась от реального старта.
        if task.started_at is None:
            task.started_at = timezone.now()
            task.save(update_fields=['started_at'])

        FeedingExecution.objects.create(
            task=task,
            section=task.plan.section,
            actual_dispensed_kg_total=total_actual_kg,
            start_time=task.started_at,
            end_time=timezone.now(),
        )

        task.status = 'completed'
        task.save(update_fields=['status'])

        if task.operator:
            OperatorPerformance.recalculate_for_operator(task.operator)

    return {'success': True, 'report_id': task.task_id, 'completed': True}


def _create_feed_bunk_residue(section_id, date_str, time_str, residue_kg, notes=''):
    section = Section.objects.get(pk=section_id)
    feeding_time = datetime.strptime(time_str, '%H:%M').time()
    return FeedBunkResidue.objects.create(
        section=section,
        date=date.fromisoformat(date_str),
        feeding_time=feeding_time,
        residue_kg=float(residue_kg),
        notes=notes,
    )


# ============================================================================
# АВТОРИЗАЦИЯ (API) – ДОБАВЛЕН tablet-auth для совместимости с Flutter
# ============================================================================

class CustomAuthToken(ObtainAuthToken):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data,
                                           context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data['user']
        token, created = Token.objects.get_or_create(user=user)
        return Response({
            'token': token.key,
            'user_id': user.pk,
            'username': user.username,
            'full_name': user.get_full_name() or user.username,
        })


class TabletAuthView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        tablet_id = request.data.get('tablet_id')
        if not tablet_id:
            return Response({'error': 'tablet_id обязателен'}, status=400)

        operator_user = User.objects.filter(username=tablet_id, role='operator').first()
        if not operator_user:
            return Response({'error': 'Оператор не найден'}, status=404)

        token, created = Token.objects.get_or_create(user=operator_user)
        return Response({
            'token': token.key,
            'user_id': operator_user.pk,
            'username': operator_user.username,
            'full_name': operator_user.get_full_name() or operator_user.username,
        })


class RegisterDeviceView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        token = request.data.get('token')
        platform = request.data.get('platform', 'android')
        operator_name = request.data.get('operator_name', '')
        device_id = request.data.get('device_id') or request.data.get('tablet_id') or ''

        device, created = Device.objects.update_or_create(
            device_id=device_id,
            defaults={
                'platform': platform,
                'operator_name': operator_name,
                'user': request.user if request.user.is_authenticated else None,
            },
        )
        return Response({
            'success': True,
            'message': f'Устройство {platform} зарегистрировано для {operator_name}',
            'registered': created,
        }, status=201)


class AlertsView(APIView):
    permission_classes = [OperatorPermission]

    def get(self, request):
        user = request.user
        if not user:
            return Response([])

        is_read = request.query_params.get('is_read')
        qs = Notification.objects.filter(user=user)
        if is_read is not None:
            is_read_bool = is_read == 'true'
            qs = qs.filter(is_read=is_read_bool)

        data = []
        for n in qs.order_by('-created_at')[:50]:
            data.append(serialize_notification(n))
        return Response(data)


class AlertMarkReadView(APIView):
    permission_classes = [OperatorPermission]

    def post(self, request, alert_id):
        user = request.user
        if not user:
            return Response({'error': 'Пользователь не найден'}, status=404)

        updated = Notification.objects.filter(pk=alert_id, user=user).update(is_read=True)
        if not updated:
            return Response({'error': 'Уведомление не найдено'}, status=404)
        return Response({'success': True})


# ============================================================================
# API ПРИЛОЖЕНИЯ РУКОВОДИТЕЛЯ (mobile_agrobovis_dashboard)
#   Приложение шлёт заголовок "Authorization: Bearer <token>" (вручную
#   введённый DRF-токен) и ожидает плоские списки JSON. Реализуем недостающие
#   эндпоинты /api/dashboard/active-tasks/, /api/dashboard/operator-load/,
#   /api/dashboard/deviations/, состыковя их с моделями ядра.
# ============================================================================

class BearerTokenAuthentication(TokenAuthentication):
    """Тот же DRF Token, но принимает префикс 'Bearer' (как в мобильном приложении)."""
    keyword = 'Bearer'


class DashboardPermission(RolePermission):
    """Доступ руководителю: зоотехник, ветеринар, staff/admin (см. RolePermission)."""
    allowed_roles = ['zootechnician', 'veterinarian']


class DashboardActiveTasksView(APIView):
    authentication_classes = [BearerTokenAuthentication]
    permission_classes = [DashboardPermission]

    def get(self, request):
        tasks = TaskAssignment.objects.filter(
            status__in=['pending', 'in_progress']
        ).select_related(
            'plan', 'plan__recipe', 'plan__section', 'mixer', 'operator'
        ).order_by('-assigned_at')
        data = []
        for t in tasks:
            data.append({
                'task_id': t.task_id,
                'status': t.status,
                'operator_name': t.operator_name,
                'recipe_name': t.plan.recipe.recipe_name if t.plan and t.plan.recipe else None,
                'section_name': t.plan.section.section_name if t.plan and t.plan.section else None,
                'mixer_name': t.mixer.mixer_name if t.mixer else None,
                'head_count': t.plan.head_count if t.plan else None,
            })
        return Response(data)


class DashboardOperatorLoadView(APIView):
    authentication_classes = [BearerTokenAuthentication]
    permission_classes = [DashboardPermission]

    def get(self, request):
        date_str = request.query_params.get('date')
        try:
            target = date.fromisoformat(date_str) if date_str else date.today()
        except ValueError:
            return Response({'error': 'Неверный формат даты, используйте YYYY-MM-DD'}, status=400)

        rows = (TaskAssignment.objects
                .filter(plan__date=target)
                .values('operator', 'operator_name')
                .annotate(
                    total_tasks=Count('task_id'),
                    completed_tasks=Count('task_id', filter=Q(status='completed')),
                ))
        data = []
        for r in rows:
            op = User.objects.filter(pk=r['operator']).first()
            full = op.get_full_name() or r['operator_name'] if op else r['operator_name']
            data.append({
                'operator_name': r['operator_name'],
                'full_name': full,
                'total_tasks': r['total_tasks'],
                'completed_tasks': r['completed_tasks'],
            })
        return Response(data)


class DashboardDeviationsView(APIView):
    authentication_classes = [BearerTokenAuthentication]
    permission_classes = [DashboardPermission]

    DEVIATION_WARN_PCT = 5.0
    DEVIATION_CRIT_PCT = 10.0

    def get(self, request):
        date_str = request.query_params.get('date')
        try:
            target = date.fromisoformat(date_str) if date_str else date.today()
        except ValueError:
            return Response({'error': 'Неверный формат даты, используйте YYYY-MM-DD'}, status=400)

        logs = (DispensingLog.objects
                .filter(timestamp__date=target, planned_kg__gt=0)
                .select_related('task', 'feed')
                .order_by('-timestamp'))
        data = []
        for log in logs:
            dev = log.deviation_pct
            if dev is None:
                continue
            if abs(dev) < self.DEVIATION_WARN_PCT:
                continue
            severity = 'critical' if abs(dev) >= self.DEVIATION_CRIT_PCT else 'warning'
            data.append({
                'task_id': log.task.task_id if log.task else None,
                'feed_name': log.feed.feed_name if log.feed else None,
                'planned_kg': round(float(log.planned_kg), 1),
                'actual_kg': round(float(log.actual_kg), 1),
                'deviation_pct': round(float(dev), 1),
                'severity': severity,
            })
        return Response(data)

# ============================================================================
# API ДЛЯ ОПЕРАТОРА (JSON) – ИЗМЕНЕНО: ДОСТУП БЕЗ АУТЕНТИФИКАЦИИ
# ============================================================================

class OperatorFeedingPlansView(APIView):
    permission_classes = [OperatorPermission]  # ИЗМЕНЕНО

    def get(self, request):
        # ИЗМЕНЕНО: получаем пользователя – если аутентифицирован, берём его, иначе первого активного
        user = request.user
        if not user:
            return Response({"count": 0, "plans": []})

        tasks = TaskAssignment.objects.filter(
            operator=user
        ).select_related(
            'plan', 'plan__recipe', 'plan__section', 'mixer'
        ).prefetch_related(
            'plan__plan_ingredients', 'plan__plan_ingredients__feed'
        ).order_by('plan__date', 'plan__schedule__time_of_day')

        plans = []
        for task in tasks:
            plan = task.plan
            components = []
            for plan_ing in plan.plan_ingredients.all():
                components.append({
                    'id': plan_ing.plan_ingredient_id,
                    'ingredient_id': plan_ing.feed.feed_id,
                    'ingredient_name': plan_ing.feed.feed_name,
                    'feed_type': plan_ing.feed.feed_type,
                    'amount_per_head_kg': None,
                    'planned_kg': float(plan_ing.planned_kg_per_mix),
                    'order': 0,
                })

            planned_date = plan.date.isoformat() if plan.date else None
            planned_time = plan.schedule.time_of_day.isoformat() if plan.schedule else None
            planned_datetime = None
            if plan.date and plan.schedule:
                planned_datetime = datetime.combine(plan.date, plan.schedule.time_of_day).isoformat()

            mixing_time_seconds = int((plan.recipe.mixing_time_min or 0) * 60)
            plans.append({
                'id': task.task_id,
                'task_id': task.task_id,
                'mixing_time_seconds': mixing_time_seconds,
                'feeding_settings': {
                    'mixing_time_seconds': mixing_time_seconds,
                },
                'planned_datetime': planned_datetime,
                'date': planned_date,
                'planned_time': planned_time,
                'meal_period': plan.schedule.meal_period if plan.schedule else None,
                'meal_period_label': plan.schedule.meal_period_label if plan.schedule else None,
                'plan_id': plan.plan_id,
                'recipe_id': plan.recipe.recipe_id,
                'ration_id': plan.recipe.recipe_id,
                'ration_name': plan.recipe.recipe_name,
                'group_id': plan.section.current_group.group_id if plan.section.current_group else None,
                'group_name': plan.section.current_group.group_name if plan.section.current_group else None,
                'section_name': plan.section.section_name,
                'complex_name': None,
                'building_name': None,
                'section': plan.section.section_name,
                'animals_count': plan.head_count,
                'planned_total_kg': round(sum(c['planned_kg'] for c in components), 2),
                'components': components,
                'notes': task.operator_name,
                'mixer_name': task.mixer.mixer_name if task.mixer else None,
                'status': task.status,
            })

        return Response({
            "count": len(plans),
            "plans": plans,
        })

class CurrentFeedingTaskView(APIView):
    permission_classes = [OperatorPermission]  # ИЗМЕНЕНО

    def get(self, request):
        # ИЗМЕНЕНО: получаем пользователя
        user = request.user
        if not user:
            return Response({"detail": "Пользователь не найден"}, status=404)

        try:
            task = TaskAssignment.objects.filter(
                operator=user,
                status='pending'
            ).select_related(
                'plan', 'plan__recipe', 'plan__section'
            ).prefetch_related(
                'plan__plan_ingredients', 'plan__plan_ingredients__feed'
            ).first()

            if not task:
                return Response({"detail": "Нет активных заданий."}, status=404)

            plan = task.plan
            if not plan:
                return Response({"detail": "У задания не указан план."}, status=404)

            total_weight = 0.0
            items = []
            for plan_ing in plan.plan_ingredients.all():
                feed = plan_ing.feed
                quantity_kg = plan_ing.planned_kg_per_mix
                total_weight += quantity_kg
                items.append({
                    "ingredient_id": feed.feed_id,
                    "ingredient_name": feed.feed_name,
                    "quantity_kg": round(quantity_kg, 2),
                })

            mixing_time_seconds = int((plan.recipe.mixing_time_min or 0) * 60)
            response_data = {
                "id": task.task_id,
                "name": plan.recipe.recipe_name,
                "total_weight_kg": round(total_weight, 2),
                "mixing_time_seconds": mixing_time_seconds,
                "items": items,
                "plan_id": plan.plan_id,
                "section_name": plan.section.section_name,
                "animals_count": plan.head_count,
                "meal_period": plan.schedule.meal_period if plan.schedule else None,
                "meal_period_label": plan.schedule.meal_period_label if plan.schedule else None,
            }
            return Response(response_data)

        except Exception as e:
            return Response({"error": str(e)}, status=500)

class TaskReportView(APIView):
    permission_classes = [OperatorPermission]  # ИЗМЕНЕНО

    def post(self, request, task_id):
        user = request.user
        try:
            task = TaskAssignment.objects.select_related(
                'plan', 'plan__section', 'plan__recipe', 'mixer', 'operator'
            ).get(task_id=task_id)
        except TaskAssignment.DoesNotExist:
            return Response({'error': 'Задание не найдено'}, status=404)

        # Нормализация формата отчёта из Flutter-приложения оператора:
        # приложение шлёт component_loads как словарь {ingredient_id: actual_kg},
        # а process_task_report ожидает список объектов
        # [{"ingredient_id": ..., "actual_kg": ...}]. Приводим к списку.
        import sys
        # Краткий лог без дампа полного тела запроса (может содержать
        # base64-изображения/видео — их печать в stderr бесполезна и шумна).
        print(f"[report] task_id={task_id} status={task.status!r} "
              f"files={list(request.FILES.keys())}", file=sys.stderr)
        data = request.data.copy() if hasattr(request.data, 'copy') else dict(request.data)
        component_loads = data.get('component_loads')
        if isinstance(component_loads, dict):
            normalized = []
            for key, value in component_loads.items():
                try:
                    ingredient_id = int(key)
                except (TypeError, ValueError):
                    ingredient_id = key
                normalized.append({
                    'ingredient_id': ingredient_id,
                    'actual_kg': value,
                })
            data['component_loads'] = normalized
        if 'distributed_kg' not in data and 'distributedKg' in data:
            data['distributed_kg'] = data['distributedKg']

        report_image = request.FILES.get('image')
        report_video = request.FILES.get('video')

        try:
            result = process_task_report(
                task, data, user=user,
                image=report_image, video=report_video,
                source='operator', operator_confirmed=False,
            )
        except PermissionError as e:
            return Response({'error': str(e)}, status=403)
        except ValueError as e:
            return Response({'error': str(e)}, status=400)
        except Exception as e:
            return Response({'error': str(e)}, status=500)

        return Response({
            'success': True,
            'report_id': task.task_id,
            'message': 'Отчёт успешно отправлен',
        }, status=201)

class FeedingSettingsView(APIView):
    permission_classes = [OperatorPermission]  # ИЗМЕНЕНО

    def get(self, request):
        user = request.user
        if not user:
            return Response({"error": "Пользователь не найден"}, status=404)

        settings, created = FeedingSettings.objects.get_or_create(
            operator=user,  # ИЗМЕНЕНО
            defaults={
                'weight_rounding': 0.5,
                'calibration_coefficient': 1.0,
                'auto_connect_scale': False,
            }
        )
        serializer = FeedingSettingsSerializer(settings)
        return Response(serializer.data)

class OperatorTasksView(OperatorFeedingPlansView):
    """Алиас /api/operator/tasks/ — тот же список планов/заданий оператора (наследуем dispatch и проверку прав)."""


class OperatorNotificationsView(APIView):
    permission_classes = [OperatorPermission]

    def get(self, request):
        user = request.user
        if not user:
            return Response({"notifications": []})

        notifications = Notification.objects.filter(user=user).select_related('task')[:50]
        data = []
        for n in notifications:
            data.append(serialize_notification(n))
        return Response({'notifications': data})

    def post(self, request):
        user = request.user
        if not user:
            return Response({"error": "Пользователь не найден"}, status=404)

        notification_id = request.data.get('notification_id')
        if notification_id:
            Notification.objects.filter(pk=notification_id, user=user).update(is_read=True)
        elif request.data.get('mark_all') is True:
            Notification.objects.filter(user=user, is_read=False).update(is_read=True)
        return Response({'success': True})


class OperatorPerformanceView(APIView):
    permission_classes = [OperatorPermission]

    def get(self, request):
        user = request.user
        if not user:
            return Response({"error": "Пользователь не найден"}, status=404)

        from .models import OperatorPerformance
        OperatorPerformance.recalculate_for_operator(user)
        perf, _ = OperatorPerformance.objects.get_or_create(operator=user)
        return Response({
            'operator': user.username,
            'total_tasks_completed': perf.total_tasks_completed,
            'avg_deviation_kg': round(perf.avg_deviation_kg, 2),
            'avg_deviation_pct': round(perf.avg_deviation_pct, 2),
            'avg_duration_min': round(perf.avg_duration_min, 1),
        })


class StartFeedingTaskView(APIView):
    permission_classes = [OperatorPermission]

    def post(self, request, task_id):
        user = request.user
        if not user:
            return Response({"error": "Пользователь не найден"}, status=404)

        try:
            with transaction.atomic():
                task = TaskAssignment.objects.select_for_update().select_related(
                    'mixer', 'plan', 'plan__section'
                ).get(task_id=task_id)

                if task.operator and task.operator.id != user.id:
                    return Response({"error": "Задание не принадлежит вам"}, status=403)

                if task.status != 'pending':
                    return Response({"error": f"Невозможно начать задание в статусе '{task.status}'"}, status=400)

                # Блокируем строку миксера, чтобы исключить race при конкурентном старте
                mixer = None
                if task.mixer:
                    mixer = Mixer.objects.select_for_update().get(pk=task.mixer.pk)

                if mixer and not mixer.is_active:
                    return Response({"error": "Миксер не активен"}, status=400)

                if mixer and not mixer.is_available and mixer.reserved_by_task_id != task.task_id:
                    # Миксер может быть общим для нескольких операторов
                    # одного плана — разрешаем старт, если резерв принадлежит
                    # заданию того же плана.
                    same_plan = (
                        mixer.reserved_by_task is not None and
                        mixer.reserved_by_task.plan_id == task.plan_id
                    )
                    if not same_plan:
                        return Response({"error": "Миксер зарезервирован другим заданием"}, status=400)

                task.status = 'in_progress'
                task.started_at = timezone.now()
                task.save(update_fields=['status', 'started_at'])

            plan = task.plan
            items = []
            total = 0.0
            for ing in plan.plan_ingredients.select_related('feed').all():
                items.append({
                    'ingredient_id': ing.feed.feed_id,
                    'ingredient_name': ing.feed.feed_name,
                    'quantity_kg': float(ing.planned_kg_per_mix),
                })
                total += float(ing.planned_kg_per_mix)

            return Response({
                'id': task.task_id,
                'status': task.status,
                'plan_id': plan.plan_id,
                'section_name': plan.section.section_name,
                'total_weight_kg': round(total, 2),
                'items': items,
            })
        except TaskAssignment.DoesNotExist:
            return Response({"error": "Задание не найдено"}, status=404)


# ============================================================================
# ОФЛАЙН-СИНХРОНИЗАЦИЯ ОТЧЁТОВ ОПЕРАТОРА (очередь на стороне мобильного приложения)
# ============================================================================

class OfflineReportSyncView(APIView):
    permission_classes = [OperatorPermission]

    def post(self, request):
        user = request.user
        reports = request.data.get('reports')
        if not isinstance(reports, list) or not reports:
            return Response(
                {'error': 'Список reports обязателен и не должен быть пустым'}, status=400
            )

        results = []
        for idx, item in enumerate(reports):
            client_report_id = item.get('client_report_id')
            if not client_report_id:
                results.append({
                    'index': idx, 'status': 'error',
                    'error': 'client_report_id обязателен',
                })
                continue

            # Идемпотентность: повторная отправка уже обработанного отчёта
            # не создаёт дубликатов — приложение может смело очищать очередь.
            existing = QueuedFeedingReport.objects.filter(
                client_report_id=client_report_id
            ).first()
            if existing and existing.status == 'done':
                results.append({
                    'index': idx, 'client_report_id': client_report_id,
                    'status': 'done', 'duplicate': True,
                })
                continue

            image = decode_base64_file(item.get('image_base64'))
            video = decode_base64_file(item.get('video_base64'))

            task_id = item.get('task_id')
            try:
                task = TaskAssignment.objects.select_related(
                    'plan', 'plan__section', 'plan__recipe', 'mixer', 'operator'
                ).get(task_id=task_id)
            except (TaskAssignment.DoesNotExist, TypeError, ValueError):
                QueuedFeedingReport.objects.create(
                    client_report_id=client_report_id, operator=user,
                    status='error', error='Задание не найдено', payload=item,
                )
                results.append({
                    'index': idx, 'client_report_id': client_report_id,
                    'status': 'error', 'error': 'Задание не найдено',
                })
                continue

            queued = QueuedFeedingReport.objects.create(
                client_report_id=client_report_id, task=task, operator=user,
                status='pending', payload=item,
            )
            try:
                process_task_report(
                    task, item, user=user,
                    image=image, video=video,
                    source='operator', operator_confirmed=False,
                )
                queued.status = 'done'
                queued.processed_at = timezone.now()
                queued.save(update_fields=['status', 'processed_at'])
                results.append({
                    'index': idx, 'client_report_id': client_report_id, 'status': 'done',
                })
            except Exception as e:
                queued.status = 'error'
                queued.error = str(e)
                queued.processed_at = timezone.now()
                queued.save(update_fields=['status', 'error', 'processed_at'])
                results.append({
                    'index': idx, 'client_report_id': client_report_id,
                    'status': 'error', 'error': str(e),
                })

        return Response({'count': len(results), 'results': results})


# ============================================================================
# ИНТЕГРАЦИЯ С ВЕСОВЫМ ТЕРМИНАЛОМ МИКСЕРА (опционально, как БалансПро/ЭВОКОРМ)
# ============================================================================

class MixerTerminalPermission(BasePermission):
    """Доступ только при включённой интеграции и совпадении токена терминала.

    Токен передаётся в заголовке 'X-Mixer-Terminal-Token' либо полем
    'terminal_token'. Пользователь не требуется — терминал авторизуется
    по секретному токену из FarmConfig."""

    def has_permission(self, request, view):
        cfg = FarmConfig.get_active()
        if not cfg.mixer_terminal_enabled or not cfg.mixer_terminal_api_token:
            return False
        token = (
            request.META.get('HTTP_X_MIXER_TERMINAL_TOKEN')
            or request.data.get('terminal_token')
            or request.query_params.get('terminal_token')
        )
        return bool(token) and token == cfg.mixer_terminal_api_token


class MixerTerminalLoadView(APIView):
    permission_classes = [MixerTerminalPermission]

    def post(self, request):
        cfg = FarmConfig.get_active()
        data = request.data

        component_loads = data.get('component_loads') or []
        mixer_id = data.get('mixer_id')
        task_id = data.get('task_id')
        terminal_id = data.get('terminal_id') or data.get('device_id') or ''
        auto_complete = data.get('complete', cfg.mixer_terminal_auto_complete)

        if not task_id and not mixer_id:
            return Response(
                {'error': 'Укажите task_id либо mixer_id'}, status=400
            )

        if task_id:
            try:
                task = TaskAssignment.objects.select_related(
                    'plan', 'plan__section', 'mixer', 'operator'
                ).get(task_id=task_id)
            except (TaskAssignment.DoesNotExist, TypeError, ValueError):
                return Response({'error': 'Задание не найдено'}, status=404)
        else:
            # Терминал знает свой миксер: берём самое свежее активное задание.
            task = (
                TaskAssignment.objects
                .filter(mixer_id=mixer_id, status__in=['pending', 'in_progress'])
                .select_related('plan', 'plan__section', 'mixer', 'operator')
                .order_by('-assigned_at')
                .first()
            )
            if not task:
                return Response(
                    {'error': 'Нет активного задания для указанного миксера'},
                    status=404,
                )

        if task.status == 'completed':
            return Response({
                'error': f'Задание уже {dict(TaskAssignment.STATUS_CHOICES).get(task.status, task.status)}',
                'task_id': task.task_id,
            }, status=400)

        item = {
            'component_loads': component_loads,
            'distributed_kg': data.get('distributed_kg', 0),
        }

        try:
            result = process_task_report(
                task, item, user=None,
                source='terminal', operator_confirmed=True,
                complete=bool(auto_complete), terminal_id=terminal_id,
            )
        except ValueError as e:
            return Response({'error': str(e), 'task_id': task.task_id}, status=400)
        except Exception as e:
            return Response({'error': str(e), 'task_id': task.task_id}, status=500)

        return Response({
            'success': True,
            'task_id': task.task_id,
            'completed': result.get('completed', False),
            'message': 'Данные с весового терминала приняты',
        }, status=201)


# ============================================================================
# API ДЛЯ /zoo/* (JSON) – без изменений
# ============================================================================

def _api_paginator(request, queryset, page_size=50):
    """Создаёт DRF-пагинатор и страницу для обычных APIView.

    Возвращает (paginator, page). Если page is None — данных меньше страницы."""
    paginator = PageNumberPagination()
    paginator.page_size = page_size
    page = paginator.paginate_queryset(queryset, request)
    return paginator, page


def _paginated(request, queryset, serializer_class):
    """Пагинирует queryset через DRF PageNumberPagination (PAGE_SIZE=50).

    Обычные APIView не применяют DEFAULT_PAGINATION_CLASS, поэтому
    пагинацию применяем явно. Возвращает конверт
    {count, next, previous, results} либо плоский список, если
    данных меньше одной страницы."""
    paginator, page = _api_paginator(request, queryset)
    if page is not None:
        data = serializer_class(page, many=True, context={'request': request}).data
        return paginator.get_paginated_response(data)
    data = serializer_class(queryset, many=True, context={'request': request}).data
    return Response(data)


class RecipeListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        recipes = Recipe.objects.all().prefetch_related('ingredients__feed', 'target_groups').order_by('recipe_id')
        return _paginated(request, recipes, RecipeSerializer)

class ScheduleView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        target_date = request.query_params.get('date')
        if target_date:
            try:
                target_date = date.fromisoformat(target_date)
            except ValueError:
                return Response({"error": "Неверный формат даты, используйте YYYY-MM-DD"}, status=400)
        else:
            target_date = date.today()

        plans = (DailyPlan.objects
                 .filter(date=target_date)
                 .select_related('schedule', 'section', 'recipe', 'mixer')
                 .prefetch_related('plan_ingredients__feed'))

        paginator, page = _api_paginator(request, plans)
        source = page if page is not None else plans

        schedule_data = []
        for plan in source:
            schedule_data.append({
                "schedule_id": plan.schedule.schedule_id,
                "section": plan.section.section_name,
                "recipe": plan.recipe.recipe_name,
                "time": plan.schedule.time_of_day.isoformat(),
                "multiplier": float(plan.schedule.multiplier),
                "head_count": plan.head_count,
                "mixer": plan.mixer.mixer_name if plan.mixer else None,
            })
        if page is not None:
            return paginator.get_paginated_response(schedule_data)
        return Response(schedule_data)

class PlansView(OperatorFeedingPlansView):
    """Алиас /zoo/plans/ — список планов/заданий оператора."""

class TasksView(OperatorFeedingPlansView):
    """Алиас /zoo/tasks/ — список планов/заданий оператора."""

class ReportsView(APIView):
    permission_classes = [IsAuthenticated]

    def _enrich_task(self, task):
        m = compute_task_metrics(task)
        execution = m['execution']
        return {
            "task_id": task.task_id,
            "plan": DailyPlanSerializer(task.plan).data,
            "operator_name": task.operator_name,
            "status": task.status,
            "assigned_at": task.assigned_at.isoformat(),
            "dispensing_logs": DispensingLogSerializer(task.dispensing_logs.all(), many=True).data,
            "dispensing_logs_data": m['logs_data'],
            "execution": FeedingExecutionSerializer(execution).data if execution else None,
            "planned_total_kg": m['planned_total'],
            "actual_total_kg": m['actual_total'],
            "deviation_kg": m['deviation_kg'],
            "deviation_pct": m['deviation_pct'],
        }

    def get(self, request):
        qs = (TaskAssignment.objects
               .filter(status='completed')
               .select_related('plan', 'plan__section', 'plan__recipe', 'mixer')
               .prefetch_related('dispensing_logs__feed', 'executions')
               .order_by('-assigned_at'))

        paginator, page = _api_paginator(request, qs)
        source = page if page is not None else qs

        result = [self._enrich_task(task) for task in source]
        if page is not None:
            return paginator.get_paginated_response(result)
        return Response(result)

class ZooIndexView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def get(self, request):
        return Response({
            "message": "API AgroBovis работает. Доступные эндпоинты:",
            "endpoints": {
                "recipes": "/zoo/recipes/",
                "schedule": "/zoo/schedule/",
                "plans": "/zoo/plans/",
                "tasks": "/zoo/tasks/",
                "reports": "/zoo/reports/",
                "residues": "/zoo/residues/",
                "api_auth": "/api/auth/",
                "tablet_auth": "/api/tablet-auth/",
                "operator_plans": "/api/operator/plans/",
                "operator_tasks": "/api/operator/tasks/",
                "current_task": "/api/operator/current-task/",
                "start_task": "/api/operator/task/<id>/start/",
                "task_report": "/api/operator/task/<id>/report/",
                "settings": "/api/operator/settings/",
                "notifications": "/api/operator/notifications/",
                "performance": "/api/operator/performance/",
                "register_device": "/api/operator/register_device/",
                "alerts": "/api/alerts/",
            }
        })


class FeedBunkResidueView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        section_id = request.query_params.get('section_id')
        target_date = request.query_params.get('date')
        qs = FeedBunkResidue.objects.all().select_related('section')
        if section_id:
            qs = qs.filter(section_id=section_id)
        if target_date:
            try:
                qs = qs.filter(date=date.fromisoformat(target_date))
            except ValueError:
                return Response({"error": "Неверный формат даты, используйте YYYY-MM-DD"}, status=400)
        data = []
        for r in qs.order_by('-date', '-feeding_time')[:100]:
            data.append({
                'residue_id': r.residue_id,
                'section_id': r.section.section_id,
                'section_name': r.section.section_name,
                'date': r.date.isoformat(),
                'feeding_time': r.feeding_time.isoformat(),
                'residue_kg': float(r.residue_kg),
                'notes': r.notes,
            })
        return Response({'residues': data})

    def post(self, request):
        section_id = request.data.get('section_id')
        date_str = request.data.get('date')
        time_str = request.data.get('feeding_time')
        residue_kg = request.data.get('residue_kg')
        notes = request.data.get('notes', '')

        if not section_id or not date_str or not time_str or residue_kg is None:
            return Response({"error": "Заполните все обязательные поля"}, status=400)

        try:
            residue = _create_feed_bunk_residue(section_id, date_str, time_str, residue_kg, notes)
            return Response({
                'success': True,
                'residue_id': residue.residue_id,
            }, status=201)
        except Section.DoesNotExist:
            return Response({"error": "Секция не найдена"}, status=404)
        except Exception as e:
            return Response({"error": str(e)}, status=400)


class DashboardPageView(ZootechnicianRequiredMixin, TemplateView):
    template_name = 'zoo/dashboard.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = date.today()
        week_ago = today - timedelta(days=7)

        context['total_recipes'] = Recipe.objects.count()
        context['total_schedules'] = FeedingSchedule.objects.count()
        context['today_plans'] = DailyPlan.objects.filter(date=today).count()
        context['pending_tasks'] = TaskAssignment.objects.filter(status='pending').count()
        context['total_animals'] = AnimalGroups.objects.aggregate(total=Sum('head_count'))['total'] or 0

        # ====================================================================
        # KPI-СТРОКА (паттерн Monitor Board: реальные показатели фермы)
        # ====================================================================
        # Молоко за сегодня (кг) — по группам, иначе по индивидуальным удоям
        milk_today = DailyMilkProduction.objects.filter(date=today).aggregate(
            total=Sum('total_milk_kg'))['total'] or Decimal('0')
        if not milk_today:
            milk_today = IndividualMilkYield.objects.filter(
                date=today, session='daily'
            ).aggregate(total=Sum('milk_kg'))['total'] or Decimal('0')

        active_animals = Animal.objects.filter(status='active').count()
        milk_per_cow = (milk_today / active_animals) if active_animals else Decimal('0')

        avg_scc = IndividualMilkYield.objects.filter(
            date__gte=today - timedelta(days=30)
        ).aggregate(avg=Avg('scc'))['avg']

        # Стельность, % (статус «стельная» от активного поголовья)
        pregnant_count = Animal.objects.filter(
            status='active', pregnancy_status='pregnant'
        ).count()
        pregnancy_pct = round(pregnant_count / active_animals * 100, 1) if active_animals else 0

        context['kpi_milk_today'] = round(float(milk_today), 0)
        context['kpi_milk_per_cow'] = round(float(milk_per_cow), 1)
        context['kpi_active_animals'] = active_animals
        context['kpi_avg_scc'] = round(float(avg_scc), 0) if avg_scc is not None else None
        context['kpi_pregnancy_pct'] = pregnancy_pct

        # ====================================================================
        # ДЕЙСТВИЯ НА СЕГОДНЯ (to-do фермера: охота, отёл, запуск, вет, просрочки)
        # ====================================================================
        cfg = FarmConfig.get_active()
        lact_len = cfg.default_lactation_length_days or 305
        dry_len = cfg.dry_period_length_days or 60
        heat_det = cfg.heat_detection_interval_days or 21

        in_heat = Animal.objects.filter(status='active', pregnancy_status='heat').count()
        calving_due = Animal.objects.filter(
            status='active',
            expected_calving_date__gte=today,
            expected_calving_date__lte=today + timedelta(days=heat_det),
        ).count()
        dry_threshold = today - timedelta(days=(lact_len - dry_len))
        dry_off_due = Animal.objects.filter(
            status='active',
            last_calving_date__lte=dry_threshold,
            pregnancy_status__in=['lactating', 'open', 'heat'],
        ).count()
        vet_pending = VeterinaryTask.objects.filter(status='pending').count()
        low_supply = sum(1 for i in SupplyItem.objects.all() if i.is_low)
        overdue_count = TaskAssignment.objects.filter(
            status='pending', assigned_at__lte=timezone.now() - timedelta(days=2)
        ).count()

        actions = [
            {'label': 'В охоте', 'count': in_heat, 'url': reverse('breeding'), 'level': 'warning'},
            {'label': 'Отёл ≤' + str(heat_det) + ' дн', 'count': calving_due, 'url': reverse('breeding'), 'level': 'info'},
            {'label': 'Запуск (сухостой) скоро', 'count': dry_off_due, 'url': reverse('breeding'), 'level': 'warning'},
            {'label': 'Ветеринарные задания', 'count': vet_pending, 'url': reverse('veterinary'), 'level': 'danger' if vet_pending else 'success'},
            {'label': 'Просроченные задания', 'count': overdue_count, 'url': reverse('tasks'), 'level': 'danger' if overdue_count else 'success'},
            {'label': 'Мало ТМЦ', 'count': low_supply, 'url': reverse('supplies'), 'level': 'danger' if low_supply else 'success'},
        ]
        context['actions_today'] = actions

        feed_data = DispensingLog.objects.filter(
            timestamp__date__gte=week_ago
        ).values('timestamp__date').annotate(total=Sum('actual_kg')).order_by('timestamp__date')
        context['feed_dates'] = [str(d['timestamp__date']) for d in feed_data]
        context['feed_totals'] = [float(d['total']) for d in feed_data]

        milk_data = DailyMilkProduction.objects.filter(
            date__gte=week_ago
        ).values('date').annotate(total=Sum('total_milk_kg')).order_by('date')
        context['milk_dates'] = [str(d['date']) for d in milk_data]
        context['milk_totals'] = [float(d['total']) for d in milk_data]

        context['top_ingredients'] = DispensingLog.objects.filter(
            timestamp__date__gte=week_ago
        ).values('feed__feed_name').annotate(total_spent=Sum('actual_kg')).order_by('-total_spent')[:5]

        context['last_rations'] = Recipe.objects.all().order_by('-date_created')[:5]

        context['stock_alerts'] = FeedBatch.objects.filter(remaining_kg__lt=100).select_related('feed')

        overdue_limit = timezone.now() - timedelta(days=2)
        context['overdue_tasks'] = TaskAssignment.objects.filter(
            status='pending',
            assigned_at__lte=overdue_limit
        ).select_related('plan__recipe')

        operator_performance = OperatorPerformance.objects.select_related('operator').all()
        operator_performance_data = []
        for op in operator_performance:
            operator_performance_data.append({
                'operator': op.operator.username,
                'full_name': op.operator.get_full_name() or op.operator.username,
                'total_tasks_completed': op.total_tasks_completed,
                'avg_deviation_kg': op.avg_deviation_kg,
                'avg_deviation_pct': op.avg_deviation_pct,
                'avg_duration_min': op.avg_duration_min,
            })
        context['operator_performance'] = operator_performance_data

        # Отклонение план/факт ПО КАЖДОМУ ОПЕРАТОРУ (несколько операторов → отдельные серии)
        deviation_rows = TaskAssignment.objects.filter(
            status='completed'
        ).select_related('plan', 'operator').prefetch_related('executions').values(
            'plan__date', 'operator__username',
            'operator__first_name', 'operator__last_name'
        ).annotate(
            planned=Sum('plan__plan_ingredients__planned_kg_per_mix'),
            actual=Sum('executions__actual_dispensed_kg_total')
        )
        dev_op_map = {}
        dev_all_dates = set()
        for d in deviation_rows:
            dt = d['plan__date']
            if not dt:
                continue
            dev_all_dates.add(dt)
            uname = d['operator__username'] or '—'
            full = (f"{d['operator__first_name']} {d['operator__last_name']}").strip() or uname
            dev_op_map.setdefault(uname, {'name': full, 'rows': {}})
            dev_op_map[uname]['rows'][dt] = (float(d['planned'] or 0), float(d['actual'] or 0))

        deviation_dates = sorted(str(x) for x in dev_all_dates)
        dev_date_objs = [date.fromisoformat(x) for x in deviation_dates]
        deviation_operators = []
        for uname, entry in dev_op_map.items():
            deviation_operators.append({
                'name': entry['name'],
                'planned': [entry['rows'].get(dt, (0, 0))[0] for dt in dev_date_objs],
                'actual': [entry['rows'].get(dt, (0, 0))[1] for dt in dev_date_objs],
            })
        context['deviation_dates'] = deviation_dates
        context['deviation_operators'] = deviation_operators

        mixer_status = Mixer.objects.annotate(
            pending_tasks=Count('tasks', filter=Q(tasks__status='pending'))
        ).values('mixer_id', 'mixer_name', 'is_active', 'is_reserved', 'capacity_kg', 'pending_tasks')
        context['mixer_status'] = list(mixer_status)

        inventory_data = FeedBatch.objects.filter(
            arrival_date__gte=week_ago
        ).values('feed__feed_name').annotate(
            total_received=Sum('quantity_kg'),
            total_spent=Sum('transactions__quantity_kg', filter=Q(transactions__operation='OUT'))
        ).annotate(remaining=F('total_received') - F('total_spent'))
        context['inventory_trends'] = list(inventory_data)

        section_metrics = AnimalGroups.objects.annotate(
            total_production=Sum('milk_production__total_milk_kg'),
            total_weighting=Count('weighting_events')
        ).values('group_id', 'group_name', 'head_count', 'avg_milk_kg', 'avg_weight_kg', 'total_production', 'total_weighting')
        context['section_metrics'] = list(section_metrics)

        unread_count = Notification.objects.filter(is_read=False).count()
        context['unread_notifications_count'] = unread_count

        user = self.request.user if self.request.user.is_authenticated else User.objects.filter(is_active=True).first()
        if user:
            notifications = Notification.objects.filter(user=user).select_related('task').order_by('-created_at')[:10]
            notifications_list = [serialize_notification(n) for n in notifications]
            context['notifications_list'] = notifications_list
        else:
            context['notifications_list'] = []

        inventory_history = FeedBatch.objects.filter(
            arrival_date__gte=week_ago
        ).values('feed__feed_name', 'arrival_date').annotate(
            quantity=Sum('quantity_kg')
        ).order_by('arrival_date')
        context['inventory_history'] = [
            {'feed': h['feed__feed_name'], 'date': str(h['arrival_date']), 'qty': float(h['quantity'] or 0)}
            for h in inventory_history
        ]

        # ====================================================================
        # НОВЫЕ ВИДЖЕТЫ (уровень профессиональных систем)
        # ====================================================================

        # 1. Статусы воспроизводства (распределение активного поголовья)
        preg_choices = dict(Animal.PREGNANCY_CHOICES)
        preg_counts = list(
            Animal.objects.filter(status='active')
            .values('pregnancy_status')
            .annotate(cnt=Count('animal_id'))
        )
        reproduction_labels = []
        reproduction_data = []
        for item in preg_counts:
            st = item['pregnancy_status'] or 'open'
            reproduction_labels.append(preg_choices.get(st, st))
            reproduction_data.append(item['cnt'])
        context['reproduction_labels'] = reproduction_labels
        context['reproduction_data'] = reproduction_data

        # 2. Лактационные кривые: средний удой по DIM (30-дневные блоки).
        # Кэшируется: цикл по всем индивидуальным удоям тяжёлый, данные фермы
        # не персональные и допускают короткую задержку актуальности.
        _lact_cache_key = 'dashboard:lactation_curve'
        _lact_cached = cache.get(_lact_cache_key)
        if _lact_cached is None:
            lact_records = (
                IndividualMilkYield.objects
                .filter(animal__last_calving_date__isnull=False)
                .select_related('animal')
                .values('date', 'animal__last_calving_date', 'milk_kg')
            )
            lact_bins = {}
            for r in lact_records:
                dim = (r['date'] - r['animal__last_calving_date']).days
                if dim < 0:
                    continue
                bin_idx = min(dim // 30, 10)  # 0..10 (0-30 ... 301+)
                lact_bins.setdefault(bin_idx, []).append(float(r['milk_kg']))
            lactation_labels = []
            lactation_data = []
            for i in range(11):
                label = f"{i * 30 + 1}-{(i + 1) * 30}" if i < 10 else "301+"
                lactation_labels.append(label)
                vals = lact_bins.get(i, [])
                lactation_data.append(round(sum(vals) / len(vals), 1) if vals else 0)
            _lact_cached = (lactation_labels, lactation_data)
            cache.set(_lact_cache_key, _lact_cached, 180)
        lactation_labels, lactation_data = _lact_cached
        context['lactation_labels'] = lactation_labels
        context['lactation_data'] = lactation_data

        # 3. Качество молока (SCC, жир, белок) за последние 30 дней
        month_ago = today - timedelta(days=30)
        quality_qs = (
            IndividualMilkYield.objects
            .filter(date__gte=month_ago)
            .values('date')
            .annotate(
                avg_scc=Avg('scc'),
                avg_fat=Avg('fat_pct'),
                avg_protein=Avg('protein_pct'),
            )
            .order_by('date')
        )
        context['quality_dates'] = [str(d['date']) for d in quality_qs]
        context['quality_scc'] = [
            float(d['avg_scc']) if d['avg_scc'] is not None else None for d in quality_qs
        ]
        context['quality_fat'] = [
            float(d['avg_fat']) if d['avg_fat'] is not None else None for d in quality_qs
        ]
        context['quality_protein'] = [
            float(d['avg_protein']) if d['avg_protein'] is not None else None for d in quality_qs
        ]

        # 5. Время смешивания по дням (среднее за день), 30 дней
        mixing_qs = (
            DailyPlan.objects
            .filter(date__gte=today - timedelta(days=30))
            .select_related('recipe')
            .values('date')
            .annotate(avg_mixing=Avg('recipe__mixing_time_min'))
            .order_by('date')
        )
        context['mixing_dates'] = [str(d['date']) for d in mixing_qs]
        context['mixing_times'] = [
            float(d['avg_mixing']) if d['avg_mixing'] is not None else None
            for d in mixing_qs
        ]

        # 4. P&L по группам: выручка от молока минус стоимость кормов.
        # Кэшируется: двойной цикл по секциям/планам всех групп при каждом запросе.
        _pnl_cache_key = 'dashboard:group_pnl'
        group_pnl = cache.get(_pnl_cache_key)
        if group_pnl is None:
            cfg = FarmConfig.get_active()
            milk_price = cfg.default_milk_price_rub
            if not milk_price:
                avg_price = MilkSale.objects.aggregate(avg=Avg('price_per_kg_rub'))['avg']
                milk_price = avg_price or Decimal('0')
            groups = AnimalGroups.objects.annotate(
                milk_total=Sum('milk_production__total_milk_kg')
            ).prefetch_related('sections__daily_plans__plan_ingredients__feed')
            group_pnl = []
            for grp in groups:
                revenue = (grp.milk_total or 0) * (milk_price or 0)
                feed_cost = 0
                for section in grp.sections.all():
                    for plan in section.daily_plans.all():
                        feed_cost += float(plan.cost_per_mix_rub)
                group_pnl.append({
                    'group_name': grp.group_name,
                    'revenue': round(float(revenue), 0),
                    'feed_cost': round(feed_cost, 0),
                    'margin': round(float(revenue) - feed_cost, 0),
                })
            cache.set(_pnl_cache_key, group_pnl, 180)
        context['group_pnl'] = group_pnl

        return context


# ============================================================================
# HTML-СТРАНИЦЫ ДЛЯ ЗООТЕХНИКА (фронтенд) – без изменений
# ============================================================================

class TabbedPageMixin:
    """Общая логика выбора активной вкладки по ?tab= для консолидированных страниц."""
    tabs = ()
    default_tab = 'recipes'

    def _tab(self, request):
        tab = request.GET.get('tab')
        return tab if tab in self.tabs else self.default_tab


class FeedingSetupPageView(TabbedPageMixin, ZootechnicianRequiredMixin, View):
    """Консолидированная страница «Рационы и планы».

    Объединяет бывшие страницы recipes / schedule / plans во вкладки одной
    страницы. Выбор активной вкладки: ?tab= (GET) либо default_tab (по URL).
    POST-обработка маршрутизируется по скрытому полю form action.
    Старые URL-имена recipes/schedule/plans перенаправлены сюда с нужным default_tab,
    поэтому существующие ссылки и редиректы продолжают работать."""
    template_name = 'zoo/feeding_setup.html'
    default_tab = 'recipes'
    tabs = ('recipes', 'schedule', 'plans')

    # ------------------------------------------------------------------ GET
    def get(self, request, *args, **kwargs):
        tab = self._tab(request)
        today = date.today()

        # Рецепты
        recipes_page = paginate(
            Recipe.objects.all().order_by('recipe_name').prefetch_related('ingredients__feed', 'target_groups'),
            request,
        )
        recipes_json = []
        for r in recipes_page.object_list:
            recipes_json.append({
                'recipe_id': r.recipe_id,
                'recipe_name': r.recipe_name,
                'mixing_time_min': float(r.mixing_time_min or 0),
                'target_groups': [
                    {'id': g.group_id, 'name': g.group_name}
                    for g in r.target_groups.all()
                ],
                'ingredients': [
                    {'feed_id': i.feed.feed_id, 'kg': float(i.kg_per_head_per_day)}
                    for i in r.ingredients.all()
                ],
            })
        groups_json = [
            {'id': g.group_id, 'name': g.group_name}
            for g in AnimalGroups.objects.all()
        ]

        # Расписания
        schedules_page = paginate(
            FeedingSchedule.objects.all().order_by('time_of_day').select_related('section', 'recipe'),
            request,
        )

        # Планы
        plans_today = DailyPlan.objects.filter(date=today).select_related(
            'section', 'recipe', 'mixer'
        )
        schedules_for_plan = FeedingSchedule.objects.all().select_related('section', 'recipe')

        context = {
            'tab': tab,
            'today': today.isoformat(),
            # recipes
            'recipes': recipes_page,
            'page_obj': recipes_page,
            'recipes_json': recipes_json,
            'groups': AnimalGroups.objects.all(),
            'feeds': Feed.objects.all(),
            'selected_groups': [],
            'groups_json': groups_json,
            # schedule
            'schedules': schedules_page,
            'all_recipes': Recipe.objects.all().order_by('recipe_name'),
            'sections': Section.objects.all(),
            # plans
            'plans': plans_today,
            'mixers': Mixer.objects.filter(is_active=True),
            'schedules_for_plan': schedules_for_plan,
        }
        return render(request, self.template_name, context)

    # ----------------------------------------------------------------- POST
    def post(self, request, *args, **kwargs):
        action = request.POST.get('action')
        if action == 'recipe':
            return self._post_recipe(request)
        if action == 'schedule':
            return self._post_schedule(request)
        if action == 'plan':
            return self._post_plan(request)
        messages.error(request, "Неизвестное действие.")
        return redirect(self.default_tab)

    # ------------------------------------------------- recipes (бывш. RecipesPageView)
    def _resolve_group_ids(self, target_groups_input):
        group_ids = []
        for group_val in target_groups_input.split(','):
            group_val = group_val.strip()
            if not group_val:
                continue
            if group_val.startswith('new_'):
                group_name = group_val[4:]
                group, created = AnimalGroups.objects.get_or_create(
                    group_name=group_name,
                    defaults={'head_count': 0}
                )
                group_ids.append(str(group.group_id))
            else:
                try:
                    group_id = int(group_val)
                    group_ids.append(str(group_id))
                except ValueError:
                    messages.warning(self.request, f"Группа '{group_val}' не найдена, будет создана при сохранении.")
                    group, created = AnimalGroups.objects.get_or_create(
                        group_name=group_val,
                        defaults={'head_count': 0}
                    )
                    group_ids.append(str(group.group_id))
        return group_ids

    def _post_recipe(self, request):
        recipe_id = request.POST.get('recipe_id')
        recipe_name = request.POST.get('recipe_name')
        target_groups_input = request.POST.get('target_groups', '')
        feed_ids = request.POST.getlist('feed_id')
        quantities = request.POST.getlist('quantity')
        mixing_time = request.POST.get('mixing_time_min')

        if not recipe_name or not target_groups_input.strip() or not feed_ids or not quantities:
            messages.error(request, "Заполните все обязательные поля.")
            return redirect('recipes')

        if len(feed_ids) != len(quantities) or any(q == '' for q in quantities):
            messages.error(request, "Некорректные данные ингредиентов.")
            return redirect('recipes')

        group_ids = self._resolve_group_ids(target_groups_input)

        if recipe_id:
            recipe = Recipe.objects.filter(pk=recipe_id).first()
            if not recipe:
                messages.error(request, "Рецепт не найден.")
                return redirect('recipes')

            recipe.recipe_name = recipe_name
            if mixing_time:
                try:
                    recipe.mixing_time_min = float(mixing_time)
                except (TypeError, ValueError):
                    pass
            recipe.save(update_fields=['recipe_name', 'mixing_time_min'])
            recipe.target_groups.set(group_ids)

            submitted = {}
            for i, feed_id in enumerate(feed_ids):
                if feed_id and quantities[i]:
                    submitted[int(feed_id)] = float(quantities[i])

            existing = {ri.feed_id: ri for ri in recipe.ingredients.all()}
            for fid, kg in submitted.items():
                ri = existing.pop(fid, None)
                if ri:
                    if float(ri.kg_per_head_per_day) != kg:
                        ri.kg_per_head_per_day = kg
                        ri.save(update_fields=['kg_per_head_per_day'])
                else:
                    RecipeIngredient.objects.create(
                        recipe=recipe, feed_id=fid, kg_per_head_per_day=kg
                    )
            for ri in existing.values():
                ri.delete()

            messages.success(request, f"Рецепт '{recipe_name}' успешно обновлён!")
        else:
            recipe = Recipe.objects.create(
                recipe_name=recipe_name,
                author=(request.user.get_full_name() or request.user.username) if request.user.is_authenticated else "Анонимный пользователь"
            )
            if mixing_time:
                try:
                    recipe.mixing_time_min = float(mixing_time)
                    recipe.save(update_fields=['mixing_time_min'])
                except (TypeError, ValueError):
                    pass
            recipe.target_groups.set(group_ids)

            for i, feed_id in enumerate(feed_ids):
                if feed_id and quantities[i]:
                    RecipeIngredient.objects.create(
                        recipe=recipe,
                        feed_id=int(feed_id),
                        kg_per_head_per_day=float(quantities[i])
                    )

            messages.success(request, f"Рецепт '{recipe_name}' успешно создан!")

        return redirect('recipes')

    # ----------------------------------------------- schedule (бывш. SchedulePageView)
    def _post_schedule(self, request):
        section_id = request.POST.get('section')
        recipe_id = request.POST.get('recipe')
        time_str = request.POST.get('time')
        multiplier = request.POST.get('multiplier')

        if not section_id or not recipe_id or not time_str:
            messages.error(request, "Заполните все обязательные поля.")
            return redirect('schedule')

        try:
            time_of_day = datetime.strptime(time_str, '%H:%M').time()
            schedule = FeedingSchedule.objects.create(
                section_id=int(section_id),
                recipe_id=int(recipe_id),
                time_of_day=time_of_day,
                multiplier=float(multiplier) if multiplier else 1.0
            )
            messages.success(request, f"Расписание для {schedule.section.section_name} добавлено.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")

        return redirect('schedule')

    # ---------------------------------------------------- plans (бывш. PlansPageView)
    def _post_plan(self, request):
        date_str = request.POST.get('date')
        schedule_id = request.POST.get('schedule')
        head_count = request.POST.get('head_count')
        mixer_id = request.POST.get('mixer')

        if not date_str or not schedule_id or not head_count:
            messages.error(request, "Заполните обязательные поля.")
            return redirect('plans')

        try:
            schedule = FeedingSchedule.objects.get(pk=schedule_id)
            plan = DailyPlan.objects.create(
                date=date.fromisoformat(date_str),
                schedule=schedule,
                section=schedule.section,
                recipe=schedule.recipe,
                head_count=int(head_count),
                mixer_id=int(mixer_id) if mixer_id else None
            )
            plan.calculate_ingredients()
            messages.success(request, f"План на {date_str} создан.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")

        return redirect('plans')


class FeedingTasksPageView(TabbedPageMixin, ZootechnicianRequiredMixin, View):
    """Консолидированная страница «Задания».

    Вкладки: tasks (назначение + все задания) и reports (отчёты по отклонениям).
    Старые URL-имена tasks/reports перенаправлены сюда с нужным default_tab."""
    template_name = 'zoo/feeding_tasks.html'
    default_tab = 'tasks'
    tabs = ('tasks', 'reports')

    def get(self, request):
        tab = self._tab(request)
        today = date.today()

        # Один план может быть назначен нескольким операторам, поэтому
        # показываем ВСЕ планы на сегодня и помечаем уже назначенных
        # операторов (чтобы форма блокировала повторное назначение).
        assigned = TaskAssignment.objects.filter(
            plan__date=today
        ).values_list('plan_id', 'operator__username')
        assigned_by_plan = {}
        for plan_id, username in assigned:
            assigned_by_plan.setdefault(plan_id, []).append(username)
        available_plans = DailyPlan.objects.filter(date=today).select_related(
            'section', 'recipe'
        ).order_by('schedule__time_of_day')
        tasks_page = paginate(
            TaskAssignment.objects.all().select_related(
                'plan', 'plan__section', 'plan__recipe', 'mixer'
            ).order_by('-assigned_at'),
            request,
        )

        reports_qs = TaskAssignment.objects.filter(status='completed').select_related(
            'plan', 'plan__section', 'plan__recipe', 'mixer'
        ).prefetch_related('dispensing_logs__feed', 'executions').order_by('-assigned_at')
        selected_operator = request.GET.get('operator')
        if tab == 'reports' and selected_operator:
            reports_qs = reports_qs.filter(operator__username=selected_operator)
        reports_page = paginate(reports_qs, request)
        enriched_reports = []
        for task in reports_page.object_list:
            m = compute_task_metrics(task)
            enriched_reports.append({
                'task_id': task.task_id,
                'operator_name': task.operator_name,
                'plan': task.plan,
                'assigned_at': task.assigned_at,
                'planned_total_kg': m['planned_total'],
                'actual_total_kg': m['actual_total'],
                'deviation_kg': m['deviation_kg'],
                'deviation_pct': m['deviation_pct'],
                'execution': m['execution'],
                'dispensing_logs_data': m['logs_data'],
            })

        context = {
            'tab': tab,
            'plans': available_plans,
            'assigned_by_plan': assigned_by_plan,
            'operators': User.objects.filter(role='operator').order_by('username'),
            'mixers': Mixer.objects.filter(is_active=True, is_reserved=False),
            'tasks': tasks_page,
            'reports': enriched_reports,
            'reports_page_obj': reports_page,
            'selected_operator': selected_operator or '',
            # _pagination.html ориентируется на page_obj — подставляем активную вкладку
            'page_obj': reports_page if tab == 'reports' else tasks_page,
        }
        return render(request, self.template_name, context)

    def post(self, request, *args, **kwargs):
        action = request.POST.get('action')
        if action == 'task':
            return self._post_task(request)
        messages.error(request, 'Неизвестное действие.')
        return redirect(self.default_tab)

    def _post_task(self, request):
        plan_id = request.POST.get('plan')
        operator_name = request.POST.get('operator')
        mixer_id = request.POST.get('mixer')

        if not plan_id or not operator_name:
            messages.error(request, 'Выберите план и оператора.')
            return redirect('tasks')

        try:
            with transaction.atomic():
                plan = DailyPlan.objects.select_for_update().get(pk=plan_id)

                operator_user = User.objects.filter(username=operator_name, role='operator').first()
                if not operator_user:
                    messages.error(request, "Оператор '%s' не найден или не имеет роли 'operator'." % operator_name)
                    return redirect('tasks')

                if TaskAssignment.objects.filter(plan=plan, operator=operator_user).exists():
                    messages.error(
                        request,
                        "Оператор '%s' уже назначен на этот план." % operator_name
                    )
                    return redirect('tasks')

                mixer = Mixer.objects.select_for_update().filter(pk=int(mixer_id)).first() if mixer_id else None
                if mixer and not mixer.is_available:
                    messages.error(request, "Миксер '%s' уже зарезервирован и недоступен." % mixer.mixer_name)
                    return redirect('tasks')

                task = TaskAssignment.objects.create(
                    plan=plan,
                    operator=operator_user,
                    operator_name=operator_user.get_full_name() or operator_user.username,
                    mixer_id=int(mixer_id) if mixer_id else None,
                    status='pending'
                )
                messages.success(request, 'Задание #%s назначено оператору %s.' % (task.task_id, operator_name))
        except DailyPlan.DoesNotExist:
            messages.error(request, 'План не найден.')
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, 'Ошибка: %s' % e)

        return redirect('tasks')


class FeedingLogPageView(TabbedPageMixin, ZootechnicianRequiredMixin, TemplateView):
    """Консолидированная страница «Учёт кормления».

    Вкладки: residues (остатки в кормушках) и consumption (расход корма).
    Старые URL-имена feeding/feed_consumption перенаправлены сюда с нужным default_tab.
    POST формы остатков создаёт FeedBunkResidue (логика как у FeedBunkResidueView)."""
    template_name = 'zoo/feeding_log.html'
    default_tab = 'residues'
    tabs = ('residues', 'consumption')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['tab'] = self._tab(self.request)

        # Остатки в кормушках
        context['residues'] = FeedBunkResidue.objects.all().select_related('section').order_by('-date', '-feeding_time')[:100]
        context['sections'] = Section.objects.all()
        context['today'] = date.today().isoformat()

        # Расход корма
        from_date = self.request.GET.get('from')
        to_date = self.request.GET.get('to')
        qs = DispensingLog.objects.all().select_related('feed')
        if from_date:
            try:
                qs = qs.filter(timestamp__date__gte=date.fromisoformat(from_date))
            except ValueError:
                from_date = None
        if to_date:
            try:
                qs = qs.filter(timestamp__date__lte=date.fromisoformat(to_date))
            except ValueError:
                to_date = None

        by_feed = qs.values(
            'feed__feed_id', 'feed__feed_name', 'feed__feed_type'
        ).annotate(total=Sum('actual_kg')).order_by('-total')

        by_date = qs.values('timestamp__date').annotate(
            total=Sum('actual_kg')
        ).order_by('timestamp__date')

        total_kg = sum(float(b['total'] or 0) for b in by_feed)
        consumption_dates = [str(d['timestamp__date']) for d in by_date]
        consumption_totals = [float(d['total'] or 0) for d in by_date]

        for b in by_feed:
            b['total'] = float(b['total'] or 0)
            b['pct'] = round((b['total'] / total_kg * 100), 1) if total_kg else 0

        # ---------- Недельная матрица расхода (7 столбцов — дни недели) ----------
        today_date = date.today()
        end_day = date.fromisoformat(to_date) if to_date else today_date
        start_day = end_day - timedelta(days=6)
        week_days = [start_day + timedelta(days=i) for i in range(7)]
        ru_wd = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']
        week_labels = [f"{ru_wd[d.weekday()]} {d.strftime('%d.%m')}" for d in week_days]

        daily_grid = {}
        for rec in qs.values('feed_id', 'timestamp__date').annotate(total=Sum('actual_kg')):
            daily_grid.setdefault(rec['feed_id'], {})[rec['timestamp__date']] = float(rec['total'] or 0)

        feed_ids = list(qs.values_list('feed_id', flat=True).distinct())
        feed_week = []
        for f in Feed.objects.filter(feed_id__in=feed_ids).order_by('feed_name'):
            days = [daily_grid.get(f.feed_id, {}).get(d, 0.0) for d in week_days]
            feed_week.append({'name': f.feed_name, 'type': f.feed_type, 'days': days, 'total': sum(days)})

        week_totals = [sum(r['days'][i] for r in feed_week) for i in range(7)]
        week_grand = sum(week_totals)

        context['by_feed'] = by_feed
        context['total_kg'] = round(total_kg, 1)
        context['consumption_dates'] = consumption_dates
        context['consumption_totals'] = consumption_totals
        context['week_labels'] = week_labels
        context['feed_week'] = feed_week
        context['week_totals'] = week_totals
        context['week_grand'] = round(week_grand, 1)
        context['from'] = from_date or ''
        context['to'] = to_date or ''
        return context

    def post(self, request, *args, **kwargs):
        action = request.POST.get('action')
        if action != 'residue':
            return redirect('feeding')
        section_id = request.POST.get('section_id')
        date_str = request.POST.get('date')
        time_str = request.POST.get('feeding_time')
        residue_kg = request.POST.get('residue_kg')
        notes = request.POST.get('notes', '')

        if not section_id or not date_str or not time_str or residue_kg is None:
            messages.error(request, "Заполните все обязательные поля.")
            return redirect('feeding')

        try:
            _create_feed_bunk_residue(section_id, date_str, time_str, residue_kg, notes)
            messages.success(request, "Остаток сохранён.")
        except Section.DoesNotExist:
            messages.error(request, "Секция не найдена.")
        except Exception as e:
            messages.error(request, str(e))

        return redirect('feeding')


class VeterinaryPageView(ZootechnicianRequiredMixin, TemplateView):
    template_name = 'zoo/veterinary.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['animals'] = Animal.objects.select_related('group').all().order_by('animal_id')
        context['active_count'] = Animal.objects.filter(status='active').count()
        context['sold_count'] = Animal.objects.filter(status='sold').count()
        context['deceased_count'] = Animal.objects.filter(status='deceased').count()

        vet_tasks_qs = VeterinaryTask.objects.select_related(
            'animal', 'assigned_to', 'assigned_by'
        ).all().order_by('-due_date', '-priority')
        vet_reports_qs = VeterinaryTaskReport.objects.select_related(
            'task', 'task__animal', 'task__assigned_to'
        ).all().order_by('-performed_at')
        tasks_page = paginate(vet_tasks_qs, self.request)
        context['tasks'] = tasks_page
        context['page_obj'] = tasks_page
        context['reports'] = paginate(vet_reports_qs, self.request, per_page=30)
        context['tasks_pending'] = vet_tasks_qs.filter(status='pending').count()
        context['tasks_completed'] = vet_tasks_qs.filter(status='completed').count()
        context['vets'] = User.objects.filter(role='veterinarian')
        return context


class IssueVeterinaryTaskView(ZootechnicianRequiredMixin, View):
    """Выдача ветеринарного задания прямо из дашборда.
    Созданное задание сразу доступно мобильному приложению через API /api/vet/tasks/."""

    def post(self, request):
        animal_id = request.POST.get('animal')
        title = request.POST.get('title')
        task_type = request.POST.get('task_type')
        description = request.POST.get('description', '')
        due_date = request.POST.get('due_date')
        medication_name = request.POST.get('medication_name', '')
        dose = request.POST.get('dose')
        administration_route = request.POST.get('administration_route', '')
        location = request.POST.get('location', '')
        priority = request.POST.get('priority')
        assigned_to_id = request.POST.get('assigned_to') or None

        if not animal_id or not title:
            messages.error(request, 'Укажите животное и заголовок задания.')
            return redirect('veterinary')

        animal = Animal.objects.filter(animal_id=animal_id).first()
        try:
            task = VeterinaryTask.objects.create(
                animal_tag=animal_id,
                animal=animal,
                title=title,
                task_type=task_type or 'other',
                description=description,
                due_date=parse_date(due_date) if due_date else None,
                medication_name=medication_name,
                dose=Decimal(dose) if dose else None,
                administration_route=administration_route,
                location=location,
                priority=float(priority) if priority else None,
                assigned_to_id=int(assigned_to_id) if assigned_to_id else None,
                assigned_by=request.user if request.user.is_authenticated else None,
            )
            messages.success(
                request,
                f'Задание #{task.task_id} «{task.title}» выдано и отправлено в мобильное приложение ветеринара.',
            )
        except Exception as e:
            messages.error(request, f'Ошибка при выдаче задания: {e}')

        return redirect('veterinary')


class ZootechnicianPageView(ZootechnicianRequiredMixin, TemplateView):
    template_name = 'zoo/zootechnician.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Обзор — переиспользуем данные обычного дашборда
        dashboard_view = DashboardPageView()
        dashboard_view.request = self.request
        dashboard_view.args = ()
        dashboard_view.kwargs = {}
        context.update(dashboard_view.get_context_data())

        # Кормление
        context['recipes'] = Recipe.objects.prefetch_related('ingredients', 'target_groups').all().order_by('-date_created')[:20]
        context['schedules'] = FeedingSchedule.objects.select_related('section').all().order_by('time_of_day')[:20]
        context['plans'] = DailyPlan.objects.select_related('section', 'recipe', 'mixer').all().order_by('-date')[:20]
        context['task_assignments'] = TaskAssignment.objects.select_related('plan', 'operator').all().order_by('-assigned_at')[:20]
        context['residues'] = FeedBunkResidue.objects.select_related('section').all().order_by('-date')[:20]

        # Склад
        context['feeds'] = Feed.objects.all().order_by('feed_name')[:50]
        context['batches'] = FeedBatch.objects.select_related('feed', 'warehouse').all().order_by('-arrival_date')[:20]
        context['transactions'] = InventoryTransaction.objects.select_related('batch__feed').all().order_by('-timestamp')[:20]
        context['forecasts'] = InventoryForecast.objects.select_related('feed').all().order_by('alert_level')[:20]

        # Животные
        context['groups'] = AnimalGroups.objects.all().order_by('group_name')
        context['animals'] = Animal.objects.select_related('group').all().order_by('animal_id')
        context['weightings'] = WeightingEvent.objects.select_related('group').all().order_by('-date')[:20]
        context['milk_by_group'] = DailyMilkProduction.objects.values('group__group_name').annotate(total=Sum('total_milk_kg')).order_by('-total')[:20]

        # Ветеринария
        context['vet_tasks'] = VeterinaryTask.objects.select_related('animal', 'assigned_to').all().order_by('-due_date')[:20]
        context['vet_reports'] = VeterinaryTaskReport.objects.select_related('task', 'task__animal').all().order_by('-performed_at')[:20]
        context['vets'] = User.objects.filter(role='veterinarian')
        return context


class GroupsPageView(ZootechnicianRequiredMixin, View):
    template_name = 'zoo/groups.html'

    def get(self, request):
        groups_page = paginate(AnimalGroups.objects.all().order_by('group_name'), request)
        context = {
            'groups': groups_page,
            'page_obj': groups_page,
            'species_choices': AnimalGroups._meta.get_field('species').choices,
        }
        return render(request, self.template_name, context)

    def post(self, request):
        group_name = request.POST.get('group_name')
        species = request.POST.get('species', 'КРС')
        head_count = request.POST.get('head_count')
        avg_weight_kg = request.POST.get('avg_weight_kg')
        avg_milk_kg = request.POST.get('avg_milk_kg')
        avg_daily_gain_g = request.POST.get('avg_daily_gain_g')

        if not group_name or not head_count:
            messages.error(request, "Заполните обязательные поля: название группы и количество голов.")
            return redirect('groups')

        try:
            group = AnimalGroups.objects.create(
                group_name=group_name,
                species=species,
                head_count=int(head_count),
                avg_weight_kg=float(avg_weight_kg) if avg_weight_kg else None,
                avg_milk_kg=float(avg_milk_kg) if avg_milk_kg else None,
                avg_daily_gain_g=int(avg_daily_gain_g) if avg_daily_gain_g else None,
            )
            messages.success(request, f"Группа '{group_name}' успешно создана.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")

        return redirect('groups')


# ============================================================================
# ВЕТЕРИНАРНЫЕ ЗАДАНИЯ — API ДЛЯ МОБИЛЬНОГО ПРИЛОЖЕНИЯ
# ============================================================================

class VetAuthToken(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        from django.contrib.auth import authenticate
        username = request.data.get('username')
        password = request.data.get('password')
        if not username or not password:
            return Response({'error': 'username и password обязательны'}, status=400)
        user = authenticate(username=username, password=password)
        if not user:
            return Response({'error': 'Неверные учётные данные'}, status=400)
        if user.role != 'veterinarian':
            return Response({'error': 'Доступ разрешён только ветеринарам'}, status=403)
        token, _ = Token.objects.get_or_create(user=user)
        return Response({
            'token': token.key,
            'user_id': user.pk,
            'username': user.username,
            'full_name': user.get_full_name() or user.username,
            'role': user.role,
        })


class VeterinaryTaskListView(APIView):
    permission_classes = [VetPermission]

    def get(self, request):
        qs = VeterinaryTask.objects.select_related('animal', 'assigned_to').all()
        if request.user.role == 'veterinarian':
            qs = qs.filter(assigned_to=request.user)
        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        serializer = VeterinaryTaskSerializer(qs, many=True)
        return Response({'count': len(serializer.data), 'tasks': serializer.data})


class VeterinaryTaskDetailView(APIView):
    permission_classes = [VetPermission]

    def get(self, request, task_id):
        try:
            task = VeterinaryTask.objects.select_related('animal', 'assigned_to').get(task_id=task_id)
        except VeterinaryTask.DoesNotExist:
            return Response({'error': 'Задание не найдено'}, status=404)
        if request.user.role == 'veterinarian' and task.assigned_to_id != request.user.id:
            return Response({'error': 'Задание не принадлежит вам'}, status=403)
        return Response(VeterinaryTaskSerializer(task).data)


class VetTaskStartView(APIView):
    permission_classes = [VetPermission]

    def post(self, request, task_id):
        try:
            task = VeterinaryTask.objects.get(task_id=task_id)
        except VeterinaryTask.DoesNotExist:
            return Response({'error': 'Задание не найдено'}, status=404)
        if task.assigned_to_id and task.assigned_to_id != request.user.id:
            return Response({'error': 'Задание не принадлежит вам'}, status=403)
        if task.status != 'pending':
            return Response({'error': f"Нельзя начать задание в статусе '{task.get_status_display()}'"}, status=400)
        task.status = 'in_progress'
        task.started_at = timezone.now()
        task.save(update_fields=['status', 'started_at'])
        return Response(VeterinaryTaskSerializer(task).data)


class VetTaskReportView(APIView):
    permission_classes = [VetPermission]

    def post(self, request, task_id):
        try:
            task = VeterinaryTask.objects.get(task_id=task_id)
        except VeterinaryTask.DoesNotExist:
            return Response({'error': 'Задание не найдено'}, status=404)
        if task.assigned_to_id and task.assigned_to_id != request.user.id:
            return Response({'error': 'Задание не принадлежит вам'}, status=403)
        if task.status not in ('pending', 'in_progress'):
            return Response({'error': f"Задание уже {task.get_status_display()}"}, status=400)

        raw_dose = request.data.get('dose')
        dose = None
        if raw_dose not in (None, ''):
            try:
                dose = Decimal(str(raw_dose))
            except (InvalidOperation, ValueError, TypeError):
                dose = None

        photo = request.FILES.get('photo') if hasattr(request, 'FILES') else None

        report = VeterinaryTaskReport.objects.create(
            task=task,
            medication_used=request.data.get('medication_used', '') or '',
            dose=dose,
            result=request.data.get('result', '') or '',
            notes=request.data.get('notes', '') or '',
            photo=photo,
        )
        task.status = 'completed'
        task.completed_at = timezone.now()
        task.save(update_fields=['status', 'completed_at'])
        return Response({
            'success': True,
            'report_id': report.report_id,
            'task': VeterinaryTaskSerializer(task).data,
        }, status=201)


# ============================================================================
# НОВЫЕ МОДУЛИ: ВОСПРОИЗВОДСТВО, ЗДОРОВЬЕ, ПРИПЛОД, ФИНАНСЫ, СКЛАД (API)
# ============================================================================

class ZooPermission(RolePermission):
    allowed_roles = ['zootechnician', 'veterinarian']


class BaseListCreateAPIView(generics.GenericAPIView,
                            mixins.ListModelMixin,
                            mixins.CreateModelMixin):
    permission_classes = [ZooPermission]
    model = None
    serializer_class = None
    order_by = None
    pagination_class = PageNumberPagination
    # Явный список полей, разрешённых для фильтрации через query-параметры.
    # Если не задан — фильтрация по параметрам не производится (безопасность:
    # нельзя фильтровать по внутренним/служебным полям модели).
    filter_fields = None

    def get_queryset(self):
        qs = self.model.objects.all()
        if self.filter_fields:
            param_filters = {
                k: v for k, v in self.request.query_params.items()
                if k in self.filter_fields
            }
            if param_filters:
                qs = qs.filter(**param_filters)
        order = self.order_by or ('-' + self.model._meta.pk.name)
        return qs.order_by(order)

    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        return self.create(request, *args, **kwargs)


class BreedingEventAPIView(BaseListCreateAPIView):
    model = BreedingEvent
    serializer_class = BreedingEventSerializer
    order_by = '-event_date'
    filter_fields = ['animal', 'event_type', 'event_date']


class AnimalHealthRecordAPIView(BaseListCreateAPIView):
    model = AnimalHealthRecord
    serializer_class = AnimalHealthRecordSerializer
    order_by = '-record_date'
    filter_fields = ['animal', 'record_type', 'record_date']


class CalfRecordAPIView(BaseListCreateAPIView):
    model = CalfRecord
    serializer_class = CalfRecordSerializer
    filter_fields = ['calf', 'status']


class IndividualMilkYieldAPIView(BaseListCreateAPIView):
    model = IndividualMilkYield
    serializer_class = IndividualMilkYieldSerializer
    order_by = '-date'
    filter_fields = ['animal', 'date', 'session']


class MilkSaleAPIView(BaseListCreateAPIView):
    model = MilkSale
    serializer_class = MilkSaleSerializer
    order_by = '-date'
    filter_fields = ['client', 'date', 'payment_status', 'quality_grade']


class LivestockSaleAPIView(BaseListCreateAPIView):
    model = LivestockSale
    serializer_class = LivestockSaleSerializer
    order_by = '-date'
    filter_fields = ['animal', 'client', 'date']


class ExpenseAPIView(BaseListCreateAPIView):
    model = Expense
    serializer_class = ExpenseSerializer
    order_by = '-date'
    filter_fields = ['category', 'date']

    def post(self, request):
        data = request.data.copy()
        if request.user.is_authenticated:
            data['created_by'] = request.user.pk
        serializer = self.serializer_class(data=data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        obj = serializer.save()
        return Response(self.serializer_class(obj).data, status=201)


class SupplyCategoryAPIView(BaseListCreateAPIView):
    model = SupplyCategory
    serializer_class = SupplyCategorySerializer


class SupplyItemAPIView(BaseListCreateAPIView):
    model = SupplyItem
    serializer_class = SupplyItemSerializer
    filter_fields = ['category']


class SupplyTransactionAPIView(BaseListCreateAPIView):
    model = SupplyTransaction
    serializer_class = SupplyTransactionSerializer
    order_by = '-timestamp'
    filter_fields = ['item', 'operation']


# ============================================================================
# ДОПОЛНИТЕЛЬНЫЕ СУЩНОСТИ (лактации, DHI, контрагенты, перемещения, конфиг)
# ============================================================================

class LactationAPIView(BaseListCreateAPIView):
    model = Lactation
    serializer_class = LactationSerializer
    order_by = '-calving_date'
    filter_fields = ['animal', 'status']


class MilkTestDayAPIView(BaseListCreateAPIView):
    model = MilkTestDay
    serializer_class = MilkTestDaySerializer
    order_by = '-test_date'
    filter_fields = ['animal', 'lactation', 'test_date']


class SupplierAPIView(BaseListCreateAPIView):
    model = Supplier
    serializer_class = SupplierSerializer


class ClientAPIView(BaseListCreateAPIView):
    model = Client
    serializer_class = ClientSerializer
    filter_fields = ['client_type']


class AnimalMoveAPIView(BaseListCreateAPIView):
    model = AnimalMove
    serializer_class = AnimalMoveSerializer
    order_by = '-move_date'
    filter_fields = ['animal', 'to_section']


class FarmConfigAPIView(APIView):
    permission_classes = [ZooPermission]

    def get(self, request):
        return Response(FarmConfigSerializer(FarmConfig.get_active()).data)

    def put(self, request):
        obj = FarmConfig.get_active()
        serializer = FarmConfigSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class MedicationAPIView(BaseListCreateAPIView):
    model = Medication
    serializer_class = MedicationSerializer


# ============================================================================
# HTML-СТРАНИЦЫ ДЛЯ НОВЫХ МОДУЛЕЙ (mobile-API-first, но нужны и для веба)
# ============================================================================

class BaseModelListView(ZootechnicianRequiredMixin, View):
    """Базовый класс для однотипных страниц «список записей» (breeding/health/calves/milk_yields).

    Подкласс задаёт: model, template_name, order_by, select_related, list_var
    и при необходимости переопределяет extra_context()."""
    model = None
    template_name = None
    order_by = None
    select_related = []
    list_var = 'items'
    include_animals = True

    def extra_context(self, request):
        return {}

    def get(self, request):
        page = paginate(
            self.model.objects.all().select_related(*self.select_related).order_by(self.order_by),
            request,
        )
        context = {self.list_var: page, 'page_obj': page}
        if self.include_animals:
            context['animals'] = Animal.objects.select_related('group', 'section').order_by('animal_id')
        context.update(self.extra_context(request))
        return render(request, self.template_name, context)


class BreedingPageView(BaseModelListView):
    template_name = 'zoo/breeding.html'
    model = BreedingEvent
    order_by = '-event_date'
    select_related = ['animal', 'performed_by']
    list_var = 'events'

    def post(self, request):
        animal_id = request.POST.get('animal')
        event_type = request.POST.get('event_type')
        event_date = request.POST.get('event_date')
        if not animal_id or not event_type or not event_date:
            messages.error(request, "Заполните животное, тип события и дату.")
            return redirect('breeding')
        try:
            animal = Animal.objects.get(animal_id=animal_id)
            event = BreedingEvent(
                animal=animal,
                event_type=event_type,
                event_date=date.fromisoformat(event_date),
                sire_id=request.POST.get('sire_id') or None,
                result=request.POST.get('result', ''),
                performed_by=request.user if request.user.is_authenticated else None,
                notes=request.POST.get('notes', ''),
            )
            ec = request.POST.get('expected_calving_date')
            if ec:
                event.expected_calving_date = date.fromisoformat(ec)
            event.save()
            messages.success(request, f"Событие воспроизводства для {animal_id} добавлено.")
        except Animal.DoesNotExist:
            messages.error(request, "Животное не найдено.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")
        return redirect('breeding')


class HealthPageView(BaseModelListView):
    template_name = 'zoo/health.html'
    model = AnimalHealthRecord
    order_by = '-record_date'
    select_related = ['animal', 'performed_by']
    list_var = 'records'

    def extra_context(self, request):
        return {'medications': Medication.objects.all()}

    def post(self, request):
        animal_id = request.POST.get('animal')
        record_type = request.POST.get('record_type')
        record_date = request.POST.get('record_date')
        if not animal_id or not record_type or not record_date:
            messages.error(request, "Заполните животное, тип записи и дату.")
            return redirect('health')
        try:
            animal = Animal.objects.get(animal_id=animal_id)
            dose = request.POST.get('dose')
            med_id = request.POST.get('medication')
            record = AnimalHealthRecord(
                animal=animal,
                record_type=record_type,
                record_date=date.fromisoformat(record_date),
                diagnosis=request.POST.get('diagnosis', ''),
                medication_name=request.POST.get('medication_name', ''),
                medication_id=int(med_id) if med_id else None,
                dose=float(dose) if dose else None,
                administration_route=request.POST.get('administration_route', ''),
                performed_by=request.user if request.user.is_authenticated else None,
                notes=request.POST.get('notes', ''),
            )
            nd = request.POST.get('next_due_date')
            if nd:
                record.next_due_date = date.fromisoformat(nd)
            record.save()
            messages.success(request, f"Запись здоровья для {animal_id} добавлена.")
        except Animal.DoesNotExist:
            messages.error(request, "Животное не найдено.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")
        return redirect('health')


class CalvesPageView(BaseModelListView):
    template_name = 'zoo/calves.html'
    model = CalfRecord
    order_by = '-birth_date'
    select_related = ['calf']
    list_var = 'calves'

    def post(self, request):
        animal_id = request.POST.get('calf')
        if not animal_id:
            messages.error(request, "Выберите животное (телёнка).")
            return redirect('calves')
        if CalfRecord.objects.filter(calf_id=animal_id).exists():
            messages.error(request, "Для этого животного карточка телёнка уже есть.")
            return redirect('calves')
        try:
            calf = Animal.objects.get(animal_id=animal_id)
            record = CalfRecord(calf=calf, notes=request.POST.get('notes', ''))
            bd = request.POST.get('birth_date')
            if bd:
                record.birth_date = date.fromisoformat(bd)
            bw = request.POST.get('birth_weight_kg')
            if bw:
                record.birth_weight_kg = float(bw)
            cm = request.POST.get('colostrum_ml')
            if cm:
                record.colostrum_ml = float(cm)
            wd = request.POST.get('weaning_date')
            if wd:
                record.weaning_date = date.fromisoformat(wd)
            ww = request.POST.get('weaning_weight_kg')
            if ww:
                record.weaning_weight_kg = float(ww)
            status_val = request.POST.get('status')
            if status_val:
                record.status = status_val
            record.save()
            messages.success(request, f"Карточка телёнка {animal_id} создана.")
        except Animal.DoesNotExist:
            messages.error(request, "Животное не найдено.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")
        return redirect('calves')


class MilkYieldsPageView(BaseModelListView):
    template_name = 'zoo/milk_yields.html'
    model = IndividualMilkYield
    order_by = '-date'
    select_related = ['animal']
    list_var = 'yields'

    def post(self, request):
        animal_id = request.POST.get('animal')
        ydate = request.POST.get('date')
        milk_kg = request.POST.get('milk_kg')
        if not animal_id or not ydate or not milk_kg:
            messages.error(request, "Заполните животное, дату и удой.")
            return redirect('milk_yields')
        try:
            animal = Animal.objects.get(animal_id=animal_id)
            record = IndividualMilkYield(
                animal=animal,
                date=date.fromisoformat(ydate),
                session=request.POST.get('session') or 'daily',
                milk_kg=float(milk_kg),
            )
            fp = request.POST.get('fat_pct')
            if fp:
                record.fat_pct = float(fp)
            pp = request.POST.get('protein_pct')
            if pp:
                record.protein_pct = float(pp)
            scc = request.POST.get('scc')
            if scc:
                record.scc = int(scc)
            record.save()
            messages.success(request, f"Индивидуальный удой для {animal_id} добавлен.")
        except Animal.DoesNotExist:
            messages.error(request, "Животное не найдено.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")
        return redirect('milk_yields')


class FinancePageView(ZootechnicianRequiredMixin, View):
    template_name = 'zoo/finance.html'

    def get(self, request):
        milk_sales_page = paginate(
            MilkSale.objects.all().select_related('client').order_by('-date'), request)
        livestock_sales_page = paginate(
            LivestockSale.objects.all().select_related('animal', 'client').order_by('-date'), request)
        expenses_page = paginate(
            Expense.objects.all().select_related('created_by').order_by('-date'), request)
        context = {
            'milk_sales': milk_sales_page,
            'livestock_sales': livestock_sales_page,
            'expenses': expenses_page,
            'page_obj': milk_sales_page,
            'animals': Animal.objects.select_related('group', 'section').order_by('animal_id'),
            'clients': Client.objects.all(),
        }
        return render(request, self.template_name, context)

    def post(self, request):
        form_type = request.POST.get('form_type')
        try:
            if form_type == 'milk':
                client_id = request.POST.get('client')
                MilkSale.objects.create(
                    date=date.fromisoformat(request.POST.get('date')),
                    quantity_kg=float(request.POST.get('quantity_kg')),
                    price_per_kg_rub=float(request.POST.get('price_per_kg_rub')),
                    client_id=int(client_id) if client_id else None,
                    buyer=request.POST.get('buyer', ''),
                    notes=request.POST.get('notes', ''),
                )
                messages.success(request, "Продажа молока добавлена.")
            elif form_type == 'livestock':
                animal_id = request.POST.get('animal')
                client_id = request.POST.get('client')
                sale = LivestockSale(
                    animal_id=animal_id if animal_id else None,
                    animal_tag=request.POST.get('animal_tag') or animal_id or '',
                    client_id=int(client_id) if client_id else None,
                    date=date.fromisoformat(request.POST.get('date')),
                    price_rub=float(request.POST.get('price_rub')),
                    buyer=request.POST.get('buyer', ''),
                    notes=request.POST.get('notes', ''),
                )
                sale.save()
                messages.success(request, "Продажа скота добавлена.")
            elif form_type == 'expense':
                Expense.objects.create(
                    date=date.fromisoformat(request.POST.get('date')),
                    category=request.POST.get('category'),
                    amount_rub=float(request.POST.get('amount_rub')),
                    note=request.POST.get('note', ''),
                    created_by=request.user if request.user.is_authenticated else None,
                )
                messages.success(request, "Расход добавлен.")
            else:
                messages.error(request, "Неизвестный тип формы.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")
        return redirect('finance')


class SuppliesPageView(ZootechnicianRequiredMixin, View):
    template_name = 'zoo/supplies.html'

    def get(self, request):
        transactions_page = paginate(
            SupplyTransaction.objects.all().select_related('item', 'item__category').order_by('-timestamp'),
            request, per_page=30,
        )
        context = {
            'categories': SupplyCategory.objects.all().order_by('name'),
            'items': SupplyItem.objects.all().select_related('category').order_by('name'),
            'transactions': transactions_page,
            'page_obj': transactions_page,
        }
        return render(request, self.template_name, context)

    def post(self, request):
        form_type = request.POST.get('form_type')
        try:
            if form_type == 'category':
                SupplyCategory.objects.create(
                    name=request.POST.get('name'),
                    description=request.POST.get('description', ''),
                )
                messages.success(request, "Категория ТМЦ добавлена.")
            elif form_type == 'item':
                mt = request.POST.get('min_threshold')
                SupplyItem.objects.create(
                    name=request.POST.get('name'),
                    category_id=int(request.POST.get('category_id')),
                    unit=request.POST.get('unit', 'шт'),
                    min_threshold=float(mt) if mt else None,
                )
                messages.success(request, "Позиция ТМЦ добавлена.")
            elif form_type == 'transaction':
                SupplyTransaction.objects.create(
                    item_id=int(request.POST.get('item_id')),
                    operation=request.POST.get('operation'),
                    quantity=float(request.POST.get('quantity')),
                    document=request.POST.get('document', ''),
                )
                messages.success(request, "Движение ТМЦ добавлено.")
            else:
                messages.error(request, "Неизвестный тип формы.")
        except Exception as e:
            if settings.DEBUG:
                raise
            messages.error(request, f"Ошибка: {e}")
        return redirect('supplies')


# ============================================================================
# ВСПОМОГАТЕЛЬНОЕ: ПАГИНАЦИЯ СПИСКОВ (HTML)
# ============================================================================

def paginate(queryset, request, per_page=25):
    paginator = Paginator(queryset, per_page)
    page_number = request.GET.get('page', 1)
    try:
        return paginator.page(page_number)
    except (EmptyPage, PageNotAnInteger):
        return paginator.page(1)


# ============================================================================
# ВЕБ: ПРОФИЛЬ / ВЫХОД ПОЛЬЗОВАТЕЛЯ
# ============================================================================

class WebLogoutView(View):
    def get(self, request):
        if request.user.is_authenticated:
            auth_logout(request)
        return redirect('dashboard')


# ============================================================================
# ВЕБ: ГЛОБАЛЬНЫЙ ПОИСК
# ============================================================================

class GlobalSearchView(ZootechnicianRequiredMixin, TemplateView):
    template_name = 'zoo/search_results.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        q = (self.request.GET.get('q') or '').strip()
        context['query'] = q
        context['results'] = None

        if q:
            from django.db.models import Q
            animals = (
                Animal.objects
                .filter(animal_id__icontains=q)
                .select_related('group', 'section')
                .order_by('animal_id')[:50]
            )
            tasks = (
                TaskAssignment.objects
                .filter(
                    Q(plan__recipe__recipe_name__icontains=q) |
                    Q(operator_name__icontains=q)
                )
                .select_related('plan__recipe', 'operator', 'mixer')
                .order_by('-assigned_at')[:50]
            )
            batches = (
                FeedBatch.objects
                .filter(feed__feed_name__icontains=q)
                .select_related('feed', 'warehouse')
                .order_by('feed__feed_name')[:50]
            )
            context['results'] = {
                'animals': animals,
                'tasks': tasks,
                'batches': batches,
            }
        return context


def health_check(request):
    """Простой health-эндпоинт для Flutter-приложения оператора.

    Приложение считает сервер «онлайн» только при ответе 200 от /api/health/.
    """
    return JsonResponse({'status': 'ok', 'message': 'AgroBovis API is running'})