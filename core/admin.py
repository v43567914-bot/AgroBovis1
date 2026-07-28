from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import (
    User, AnimalGroups, Section, Animal, Feed, Mixer, Recipe, RecipeIngredient,
    FeedingSchedule, DailyPlan, PlanIngredient, TaskAssignment, Notification,
    OperatorPerformance, DispensingLog, FeedingExecution, FeedBunkResidue,
    Warehouse, FeedBatch, InventoryTransaction, InventoryForecast,
    DailyMilkProduction, WeightingEvent, FeedingSettings,
    VeterinaryTask, VeterinaryTaskReport,
    BreedingEvent, AnimalHealthRecord, CalfRecord, IndividualMilkYield,
    MilkSale, LivestockSale, Expense, SupplyCategory, SupplyItem,
    SupplyTransaction, Device,
    Lactation, MilkTestDay, Supplier, Client, AnimalMove, FarmConfig, Medication,
)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ['username', 'email', 'first_name', 'last_name', 'role', 'phone', 'is_staff', 'is_active']
    list_filter = ['role', 'is_staff', 'is_active']
    search_fields = ['username', 'email', 'first_name', 'last_name', 'phone']
    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        ('Личная информация', {'fields': ('first_name', 'last_name', 'email', 'phone', 'role')}),
        ('Права доступа', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Важная дата', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'first_name', 'last_name', 'email', 'phone', 'role', 'password1', 'password2'),
        }),
    )


@admin.register(AnimalGroups)
class AnimalGroupsAdmin(admin.ModelAdmin):
    list_display = ['group_name', 'species', 'head_count', 'avg_weight_kg', 'avg_milk_kg']
    search_fields = ['group_name', 'species']
    list_filter = ['species']


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ['section_name', 'capacity', 'current_group']
    search_fields = ['section_name']


@admin.register(Feed)
class FeedAdmin(admin.ModelAdmin):
    list_display = ['feed_name', 'feed_type', 'unit', 'price_per_kg_rub', 'dry_matter_pct']
    list_filter = ['feed_type']
    search_fields = ['feed_name']


@admin.register(Mixer)
class MixerAdmin(admin.ModelAdmin):
    list_display = ['mixer_name', 'capacity_kg', 'is_active', 'is_reserved', 'reserved_until']
    list_filter = ['is_active', 'is_reserved']


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ['recipe_name', 'get_target_groups', 'date_created', 'author', 'mixing_time_min', 'cost_per_head_rub']
    list_filter = ['target_groups', 'date_created']
    search_fields = ['recipe_name', 'author']
    filter_horizontal = ['target_groups']

    def get_target_groups(self, obj):
        return ", ".join([g.group_name for g in obj.target_groups.all()])
    get_target_groups.short_description = 'Целевые группы'


@admin.register(RecipeIngredient)
class RecipeIngredientAdmin(admin.ModelAdmin):
    list_display = ['recipe', 'feed', 'kg_per_head_per_day']
    list_filter = ['recipe', 'feed']


@admin.register(FeedingSchedule)
class FeedingScheduleAdmin(admin.ModelAdmin):
    list_display = ['section', 'recipe', 'time_of_day', 'multiplier']
    list_filter = ['section', 'recipe', 'time_of_day']


class PlanIngredientInline(admin.TabularInline):
    model = PlanIngredient
    fields = ['feed', 'planned_kg_per_mix']
    readonly_fields = ['planned_kg_per_mix']
    extra = 0
    can_delete = False


@admin.register(DailyPlan)
class DailyPlanAdmin(admin.ModelAdmin):
    list_display = ['date', 'section', 'recipe', 'head_count', 'mixer', 'generated_at']
    list_filter = ['date', 'section', 'recipe', 'mixer']
    search_fields = ['recipe__recipe_name']
    inlines = [PlanIngredientInline]


@admin.register(Animal)
class AnimalAdmin(admin.ModelAdmin):
    list_display = ['animal_id', 'group', 'breed', 'sex', 'birth_date', 'arrival_date', 'status', 'exit_reason']
    list_filter = ['status', 'sex', 'group', 'breed']
    search_fields = ['animal_id']


@admin.register(InventoryForecast)
class InventoryForecastAdmin(admin.ModelAdmin):
    list_display = ['forecast_id', 'feed', 'forecast_date', 'current_stock_kg', 'daily_consumption_kg', 'days_until_depletion', 'alert_level']
    list_filter = ['alert_level', 'forecast_date']
    search_fields = ['feed__feed_name']


@admin.register(TaskAssignment)
class TaskAssignmentAdmin(admin.ModelAdmin):
    list_display = ['task_id', 'plan', 'operator_name', 'mixer', 'status', 'assigned_at']
    list_filter = ['status', 'operator_name', 'mixer']
    search_fields = ['operator_name', 'plan__recipe__recipe_name']


@admin.register(DispensingLog)
class DispensingLogAdmin(admin.ModelAdmin):
    list_display = ['log_id', 'task', 'feed', 'planned_kg', 'actual_kg', 'deviation_kg', 'timestamp']
    list_filter = ['task', 'feed', 'timestamp']
    date_hierarchy = 'timestamp'


@admin.register(FeedingExecution)
class FeedingExecutionAdmin(admin.ModelAdmin):
    list_display = ['execution_id', 'task', 'section', 'actual_dispensed_kg_total', 'meal_period', 'start_time', 'end_time']
    list_filter = ['section', 'meal_period', 'start_time']


@admin.register(FeedBunkResidue)
class FeedBunkResidueAdmin(admin.ModelAdmin):
    list_display = ['residue_id', 'section', 'date', 'feeding_time', 'residue_kg', 'notes']
    list_filter = ['section', 'date', 'feeding_time']


@admin.register(Warehouse)
class WarehouseAdmin(admin.ModelAdmin):
    list_display = ['warehouse_name']
    search_fields = ['warehouse_name']


@admin.register(FeedBatch)
class FeedBatchAdmin(admin.ModelAdmin):
    list_display = ['batch_id', 'feed', 'warehouse', 'arrival_date', 'quantity_kg', 'remaining_kg']
    list_filter = ['feed', 'warehouse', 'arrival_date']


@admin.register(InventoryTransaction)
class InventoryTransactionAdmin(admin.ModelAdmin):
    list_display = ['transaction_id', 'batch', 'operation', 'quantity_kg', 'document', 'timestamp']
    list_filter = ['operation', 'batch', 'timestamp']


@admin.register(DailyMilkProduction)
class DailyMilkProductionAdmin(admin.ModelAdmin):
    list_display = ['id', 'group', 'date', 'total_milk_kg', 'avg_fat_pct', 'avg_protein_pct']
    list_filter = ['group', 'date']
    date_hierarchy = 'date'


@admin.register(WeightingEvent)
class WeightingEventAdmin(admin.ModelAdmin):
    list_display = ['event_id', 'animal', 'group', 'date', 'avg_weight_kg']
    list_filter = ['group', 'date']
    search_fields = ['animal__animal_id']


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ['notification_id', 'user', 'notification_type', 'message', 'is_read', 'created_at']
    list_filter = ['notification_type', 'is_read', 'created_at']
    search_fields = ['user__username', 'message']


@admin.register(OperatorPerformance)
class OperatorPerformanceAdmin(admin.ModelAdmin):
    list_display = ['operator', 'total_tasks_completed', 'avg_deviation_kg', 'avg_deviation_pct', 'avg_duration_min']
    list_filter = ['total_tasks_completed']
    search_fields = ['operator__username']


@admin.register(VeterinaryTask)
class VeterinaryTaskAdmin(admin.ModelAdmin):
    list_display = ['task_id', 'title', 'get_task_type_display', 'animal_tag', 'status', 'assigned_to', 'due_date']
    list_filter = ['task_type', 'status', 'assigned_to']
    search_fields = ['title', 'animal_tag', 'description']


@admin.register(VeterinaryTaskReport)
class VeterinaryTaskReportAdmin(admin.ModelAdmin):
    list_display = ['report_id', 'task', 'performed_at', 'medication_used', 'result']
    list_filter = ['result', 'performed_at']


@admin.register(FeedingSettings)
class FeedingSettingsAdmin(admin.ModelAdmin):
    list_display = ['operator', 'weight_rounding', 'calibration_coefficient', 'auto_connect_scale']
    search_fields = ['operator__username']


@admin.register(BreedingEvent)
class BreedingEventAdmin(admin.ModelAdmin):
    list_display = ['event_id', 'animal', 'get_event_type_display', 'event_date', 'result', 'expected_calving_date']
    list_filter = ['event_type', 'event_date']
    search_fields = ['animal__animal_id', 'result']


@admin.register(AnimalHealthRecord)
class AnimalHealthRecordAdmin(admin.ModelAdmin):
    list_display = ['record_id', 'animal', 'get_record_type_display', 'record_date', 'diagnosis', 'medication_name', 'next_due_date', 'withdrawal_milk_end', 'withdrawal_meat_end']
    list_filter = ['record_type', 'record_date']
    search_fields = ['animal__animal_id', 'diagnosis', 'medication_name']
    date_hierarchy = 'record_date'


@admin.register(CalfRecord)
class CalfRecordAdmin(admin.ModelAdmin):
    list_display = ['calf', 'birth_date', 'birth_weight_kg', 'weaning_date', 'status']
    list_filter = ['status']
    search_fields = ['calf__animal_id']


@admin.register(IndividualMilkYield)
class IndividualMilkYieldAdmin(admin.ModelAdmin):
    list_display = ['record_id', 'animal', 'date', 'session', 'milk_kg', 'fat_pct', 'protein_pct', 'lactose_pct', 'scc']
    list_filter = ['date', 'session']
    search_fields = ['animal__animal_id']
    date_hierarchy = 'date'


@admin.register(MilkSale)
class MilkSaleAdmin(admin.ModelAdmin):
    list_display = ['sale_id', 'date', 'client', 'quantity_kg', 'price_per_kg_rub', 'total_rub', 'payment_status', 'invoice_no']
    list_filter = ['date', 'payment_status', 'quality_grade']
    search_fields = ['buyer', 'invoice_no']
    date_hierarchy = 'date'


@admin.register(LivestockSale)
class LivestockSaleAdmin(admin.ModelAdmin):
    list_display = ['sale_id', 'animal_tag', 'client', 'date', 'price_rub', 'buyer']
    list_filter = ['date']
    search_fields = ['animal_tag', 'buyer']


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ['expense_id', 'date', 'get_category_display', 'amount_rub', 'note', 'created_by']
    list_filter = ['category', 'date']
    date_hierarchy = 'date'


@admin.register(SupplyCategory)
class SupplyCategoryAdmin(admin.ModelAdmin):
    list_display = ['name']
    search_fields = ['name']


@admin.register(SupplyItem)
class SupplyItemAdmin(admin.ModelAdmin):
    list_display = ['name', 'category', 'unit', 'current_quantity', 'min_threshold', 'is_low']
    list_filter = ['category']
    search_fields = ['name']


@admin.register(SupplyTransaction)
class SupplyTransactionAdmin(admin.ModelAdmin):
    list_display = ['transaction_id', 'item', 'operation', 'quantity', 'document', 'timestamp']
    list_filter = ['operation', 'timestamp']


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ['device_id', 'platform', 'operator_name', 'user', 'last_seen', 'registered_at']
    list_filter = ['platform']
    search_fields = ['device_id', 'operator_name']


@admin.register(Lactation)
class LactationAdmin(admin.ModelAdmin):
    list_display = ['lactation_id', 'animal', 'lactation_number', 'calving_date', 'dry_off_date', 'status', 'calf_gender', 'dystocia', 'days_in_milk']
    list_filter = ['status', 'calf_gender', 'dystocia']
    search_fields = ['animal__animal_id']
    date_hierarchy = 'calving_date'


@admin.register(MilkTestDay)
class MilkTestDayAdmin(admin.ModelAdmin):
    list_display = ['record_id', 'animal', 'lactation', 'test_date', 'milk_kg', 'fat_pct', 'protein_pct', 'lactose_pct', 'scc']
    list_filter = ['test_date']
    search_fields = ['animal__animal_id']
    date_hierarchy = 'test_date'


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ['supplier_id', 'name', 'contact_person', 'phone', 'email']
    search_fields = ['name', 'contact_person', 'phone']


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ['client_id', 'name', 'client_type', 'contact_person', 'phone', 'email']
    list_filter = ['client_type']
    search_fields = ['name', 'contact_person', 'phone']


@admin.register(AnimalMove)
class AnimalMoveAdmin(admin.ModelAdmin):
    list_display = ['move_id', 'animal', 'from_section', 'to_section', 'move_date', 'reason']
    list_filter = ['move_date', 'to_section']
    search_fields = ['animal__animal_id']


@admin.register(Medication)
class MedicationAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'withdrawal_milk_days', 'withdrawal_meat_days', 'default_route']
    search_fields = ['name']
