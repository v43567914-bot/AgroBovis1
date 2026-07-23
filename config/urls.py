from django.contrib import admin
from django.urls import path
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic.base import RedirectView

from core.views import (
    # API
    CustomAuthToken,
    TabletAuthView,
    RegisterDeviceView,
    AlertsView,
    AlertMarkReadView,
    health_check,
    DashboardActiveTasksView,
    DashboardOperatorLoadView,
    DashboardDeviationsView,
    OperatorFeedingPlansView,
    OperatorTasksView,
    CurrentFeedingTaskView,
    StartFeedingTaskView,
    TaskReportView,
    FeedingSettingsView,
    OperatorNotificationsView,
    OperatorPerformanceView,
    FeedBunkResidueView,
    OfflineReportSyncView,
    MixerTerminalLoadView,
    RecipeListView,
    ScheduleView,
    PlansView,
    TasksView,
    ReportsView,
    ZooIndexView,
    # Ветеринарные задания (мобильное приложение)
    VetAuthToken,
    VeterinaryTaskListView,
    VeterinaryTaskDetailView,
    VetTaskStartView,
    VetTaskReportView,
    # HTML страницы
    DashboardPageView,
    FeedingSetupPageView,
    FeedingTasksPageView,
    FeedingLogPageView,
    VeterinaryPageView,
    IssueVeterinaryTaskView,
    ZootechnicianPageView,
    GroupsPageView,
    # HTML-страницы новых модулей
    BreedingPageView,
    HealthPageView,
    CalvesPageView,
    MilkYieldsPageView,
    FinancePageView,
    SuppliesPageView,
    # Новые модули (API)
    BreedingEventAPIView,
    AnimalHealthRecordAPIView,
    CalfRecordAPIView,
    IndividualMilkYieldAPIView,
    MilkSaleAPIView,
    LivestockSaleAPIView,
    ExpenseAPIView,
    SupplyCategoryAPIView,
    SupplyItemAPIView,
    SupplyTransactionAPIView,
    # Дополнительные сущности (лактации, DHI, контрагенты, перемещения, конфиг)
    LactationAPIView,
    MilkTestDayAPIView,
    SupplierAPIView,
    ClientAPIView,
    AnimalMoveAPIView,
    FarmConfigAPIView,
    MedicationAPIView,
    # Веб: профиль/выход и глобальный поиск
    WebLogoutView,
    GlobalSearchView,
)

urlpatterns = [
    path('', RedirectView.as_view(url='/dashboard/', permanent=False), name='root'),

    # HTML-страницы для зоотехника
    path('dashboard/', DashboardPageView.as_view(), name='dashboard'),
    # Консолидированная страница «Рационы и планы» (вкладки Рецепты/Расписание/Планы).
    # Старые URL-имена сохранены и перенаправлены сюда с нужной вкладкой по умолчанию.
    path('feeding/setup/', FeedingSetupPageView.as_view(default_tab='recipes'), name='feeding_setup'),
    path('recipes/', FeedingSetupPageView.as_view(default_tab='recipes'), name='recipes'),
    path('schedule/', FeedingSetupPageView.as_view(default_tab='schedule'), name='schedule'),
    path('plans/', FeedingSetupPageView.as_view(default_tab='plans'), name='plans'),
    path('feeding/log/', FeedingLogPageView.as_view(default_tab='residues'), name='feeding_log'),
    path('feeding/', FeedingLogPageView.as_view(default_tab='residues'), name='feeding'),
    path('feed-consumption/', FeedingLogPageView.as_view(default_tab='consumption'), name='feed_consumption'),
    path('veterinary/', VeterinaryPageView.as_view(), name='veterinary'),
    path('veterinary/issue/', IssueVeterinaryTaskView.as_view(), name='vet_issue_task'),
    path('zootechnician/', ZootechnicianPageView.as_view(), name='zootechnician'),
    path('tasks/', FeedingTasksPageView.as_view(default_tab='tasks'), name='tasks'),
    path('reports/', FeedingTasksPageView.as_view(default_tab='reports'), name='reports'),
    path('feeding/tasks/', FeedingTasksPageView.as_view(default_tab='tasks'), name='feeding_tasks'),
    path('groups/', GroupsPageView.as_view(), name='groups'),

    # HTML-страницы новых модулей
    path('breeding/', BreedingPageView.as_view(), name='breeding'),
    path('health/', HealthPageView.as_view(), name='health'),
    path('calves/', CalvesPageView.as_view(), name='calves'),
    path('milk-yields/', MilkYieldsPageView.as_view(), name='milk_yields'),
    path('finance/', FinancePageView.as_view(), name='finance'),
    path('supplies/', SuppliesPageView.as_view(), name='supplies'),

    path('admin/', admin.site.urls),

    # API-эндпоинты (JSON)
    path('zoo/recipes/', RecipeListView.as_view(), name='zoo_recipes'),
    path('zoo/schedule/', ScheduleView.as_view(), name='zoo_schedule'),
    path('zoo/plans/', PlansView.as_view(), name='zoo_plans'),
    path('zoo/tasks/', TasksView.as_view(), name='zoo_tasks'),
    path('zoo/reports/', ReportsView.as_view(), name='zoo_reports'),
    path('zoo/residues/', FeedBunkResidueView.as_view(), name='zoo_residues'),
    path('zoo/', ZooIndexView.as_view(), name='zoo_index'),

    # Новые модули (воспроизводство, здоровье, приплод, финансы, склад)
    path('zoo/breeding/', BreedingEventAPIView.as_view(), name='zoo_breeding'),
    path('zoo/health/', AnimalHealthRecordAPIView.as_view(), name='zoo_health'),
    path('zoo/calves/', CalfRecordAPIView.as_view(), name='zoo_calves'),
    path('zoo/milk-yields/', IndividualMilkYieldAPIView.as_view(), name='zoo_milk_yields'),
    path('zoo/finance/milk-sales/', MilkSaleAPIView.as_view(), name='zoo_milk_sales'),
    path('zoo/finance/livestock-sales/', LivestockSaleAPIView.as_view(), name='zoo_livestock_sales'),
    path('zoo/finance/expenses/', ExpenseAPIView.as_view(), name='zoo_expenses'),
    path('zoo/supplies/categories/', SupplyCategoryAPIView.as_view(), name='zoo_supply_categories'),
    path('zoo/supplies/items/', SupplyItemAPIView.as_view(), name='zoo_supply_items'),
    path('zoo/supplies/transactions/', SupplyTransactionAPIView.as_view(), name='zoo_supply_transactions'),

    # Дополнительные сущности
    path('zoo/lactations/', LactationAPIView.as_view(), name='zoo_lactations'),
    path('zoo/milk-test-days/', MilkTestDayAPIView.as_view(), name='zoo_milk_test_days'),
    path('zoo/suppliers/', SupplierAPIView.as_view(), name='zoo_suppliers'),
    path('zoo/clients/', ClientAPIView.as_view(), name='zoo_clients'),
    path('zoo/animal-moves/', AnimalMoveAPIView.as_view(), name='zoo_animal_moves'),
    path('zoo/farm-config/', FarmConfigAPIView.as_view(), name='zoo_farm_config'),
    path('zoo/medications/', MedicationAPIView.as_view(), name='zoo_medications'),

    # Веб: выход и глобальный поиск
    path('logout/', WebLogoutView.as_view(), name='logout'),
    path('search/', GlobalSearchView.as_view(), name='global_search'),

    # API для оператора
    path('api/health/', health_check, name='api_health'),
    path('api/auth/', CustomAuthToken.as_view(), name='api_token_auth'),
    path('api/tablet-auth/', TabletAuthView.as_view(), name='tablet_auth'),
    path('api/operator/register_device/', RegisterDeviceView.as_view(), name='register_device'),
    path('api/operator/plans/', OperatorFeedingPlansView.as_view(), name='operator_plans'),
    path('api/operator/tasks/', OperatorTasksView.as_view(), name='operator_tasks'),
    path('api/operator/current-task/', CurrentFeedingTaskView.as_view(), name='current_task'),
    path('api/operator/task/<int:task_id>/start/', StartFeedingTaskView.as_view(), name='start_task'),
    path('api/operator/task/<int:task_id>/report/', TaskReportView.as_view(), name='task_report'),
    path('api/operator/settings/', FeedingSettingsView.as_view(), name='feeding_settings'),
    path('api/operator/notifications/', OperatorNotificationsView.as_view(), name='operator_notifications'),
    path('api/operator/performance/', OperatorPerformanceView.as_view(), name='operator_performance'),
    # Офлайн-синхронизация: пакетная выгрузка очереди отчётов оператора
    path('api/operator/sync-reports/', OfflineReportSyncView.as_view(), name='sync_reports'),
    path('api/alerts/', AlertsView.as_view(), name='alerts_list'),
    path('api/alerts/<int:alert_id>/read/', AlertMarkReadView.as_view(), name='alert_mark_read'),

    # Весовой терминал миксера (опциональная интеграция «железа»)
    path('api/mixer-terminal/load/', MixerTerminalLoadView.as_view(), name='mixer_terminal_load'),

    # API приложения руководителя (mobile_agrobovis_dashboard)
    path('api/dashboard/active-tasks/', DashboardActiveTasksView.as_view(), name='dashboard_active_tasks'),
    path('api/dashboard/operator-load/', DashboardOperatorLoadView.as_view(), name='dashboard_operator_load'),
    path('api/dashboard/deviations/', DashboardDeviationsView.as_view(), name='dashboard_deviations'),

    # Ветеринарные задания (мобильное приложение)
    path('api/vet/auth/', VetAuthToken.as_view(), name='vet_auth'),
    path('api/vet/tasks/', VeterinaryTaskListView.as_view(), name='vet_tasks'),
    path('api/vet/tasks/<int:task_id>/', VeterinaryTaskDetailView.as_view(), name='vet_task_detail'),
    path('api/vet/tasks/<int:task_id>/start/', VetTaskStartView.as_view(), name='vet_task_start'),
    path('api/vet/tasks/<int:task_id>/report/', VetTaskReportView.as_view(), name='vet_task_report'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)