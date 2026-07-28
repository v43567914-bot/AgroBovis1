from rest_framework import serializers
from .models import (
    Recipe, RecipeIngredient, Feed, FeedingSchedule, Section,
    DailyPlan, PlanIngredient, TaskAssignment, DispensingLog,
    FeedingExecution, AnimalGroups, Mixer, User, FeedingSettings,
    VeterinaryTask, VeterinaryTaskReport,
    BreedingEvent, AnimalHealthRecord, CalfRecord, IndividualMilkYield,
    MilkSale, LivestockSale, Expense, SupplyCategory, SupplyItem,
    SupplyTransaction, Device, Animal,
    Lactation, MilkTestDay, Supplier, Client, AnimalMove, FarmConfig, Medication,
)


class FeedSerializer(serializers.ModelSerializer):
    class Meta:
        model = Feed
        fields = ['feed_id', 'feed_name', 'feed_type', 'unit', 'price_per_kg_rub']


class RecipeIngredientSerializer(serializers.ModelSerializer):
    feed = FeedSerializer(read_only=True)
    
    class Meta:
        model = RecipeIngredient
        fields = ['ingredient_id', 'feed', 'kg_per_head_per_day']


class RecipeSerializer(serializers.ModelSerializer):
    ingredients = RecipeIngredientSerializer(many=True, read_only=True)
    target_groups = serializers.StringRelatedField(many=True, read_only=True)
    cost_per_head_rub = serializers.ReadOnlyField()
    cost_per_head_is_complete = serializers.ReadOnlyField()
    mixing_time_min = serializers.DecimalField(max_digits=4, decimal_places=1, read_only=True)

    class Meta:
        model = Recipe
        fields = ['recipe_id', 'recipe_name', 'target_groups', 'date_created', 'author',
                  'ingredients', 'cost_per_head_rub', 'cost_per_head_is_complete', 'mixing_time_min']


class SectionSerializer(serializers.ModelSerializer):
    current_group = serializers.StringRelatedField(read_only=True)
    
    class Meta:
        model = Section
        fields = ['section_id', 'section_name', 'capacity', 'current_group']


class FeedingScheduleSerializer(serializers.ModelSerializer):
    section = SectionSerializer(read_only=True)
    recipe = RecipeSerializer(read_only=True)
    
    class Meta:
        model = FeedingSchedule
        fields = ['schedule_id', 'section', 'recipe', 'time_of_day', 'multiplier']


class PlanIngredientSerializer(serializers.ModelSerializer):
    feed = FeedSerializer(read_only=True)
    
    class Meta:
        model = PlanIngredient
        fields = ['plan_ingredient_id', 'feed', 'planned_kg_per_mix']


class DailyPlanSerializer(serializers.ModelSerializer):
    plan_ingredients = PlanIngredientSerializer(many=True, read_only=True)
    section = SectionSerializer(read_only=True)
    recipe = RecipeSerializer(read_only=True)
    mixer_name = serializers.CharField(source='mixer.mixer_name', read_only=True)
    cost_per_mix_rub = serializers.ReadOnlyField()
    cost_per_mix_is_complete = serializers.ReadOnlyField()
    total_planned_kg = serializers.ReadOnlyField()

    class Meta:
        model = DailyPlan
        fields = ['plan_id', 'date', 'section', 'recipe', 'head_count', 'mixer',
                  'plan_ingredients', 'cost_per_mix_rub', 'cost_per_mix_is_complete', 'total_planned_kg']


class TaskAssignmentSerializer(serializers.ModelSerializer):
    plan = DailyPlanSerializer(read_only=True)
    mixer_name = serializers.CharField(source='mixer.mixer_name', read_only=True)
    
    class Meta:
        model = TaskAssignment
        fields = ['task_id', 'plan', 'operator_name', 'mixer', 'assigned_at', 'status']


class DispensingLogSerializer(serializers.ModelSerializer):
    feed = FeedSerializer(read_only=True)
    deviation_kg = serializers.ReadOnlyField()
    deviation_pct = serializers.ReadOnlyField()
    
    class Meta:
        model = DispensingLog
        fields = ['log_id', 'feed', 'planned_kg', 'actual_kg', 'timestamp', 'deviation_kg',
                  'deviation_pct', 'source', 'terminal_id', 'operator_confirmed']


class FeedingExecutionSerializer(serializers.ModelSerializer):
    section = SectionSerializer(read_only=True)
    meal_period = serializers.ChoiceField(choices=FeedingExecution.MEAL_PERIOD_CHOICES, read_only=True)

    class Meta:
        model = FeedingExecution
        fields = ['execution_id', 'section', 'actual_dispensed_kg_total', 'meal_period', 'start_time', 'end_time']


# ---------- НОВЫЙ СЕРИАЛИЗАТОР ДЛЯ НАСТРОЕК ----------
class FeedingSettingsSerializer(serializers.ModelSerializer):
    operator = serializers.StringRelatedField(read_only=True)
    
    class Meta:
        model = FeedingSettings
        fields = ['operator', 'weight_rounding', 'calibration_coefficient', 'auto_connect_scale']


# СЕРИАЛИЗАТОР ДЛЯ ОТЧЁТОВ (заглушка — отчёты формируются на стороне view)
class ReportSerializer(serializers.Serializer):
    task_id = serializers.IntegerField()
    plan = DailyPlanSerializer()
    operator_name = serializers.CharField()
    status = serializers.CharField()
    assigned_at = serializers.DateTimeField()
    dispensing_logs = DispensingLogSerializer(many=True)
    execution = FeedingExecutionSerializer(allow_null=True)


# ---------- ВЕТЕРИНАРНЫЕ ЗАДАНИЯ ----------
class VeterinaryTaskSerializer(serializers.ModelSerializer):
    animal_tag = serializers.CharField(required=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    type_display = serializers.CharField(source='get_task_type_display', read_only=True)

    class Meta:
        model = VeterinaryTask
        fields = [
            'task_id', 'animal_tag', 'title', 'task_type', 'type_display',
            'description', 'due_date', 'location', 'priority',
            'medication_name', 'dose', 'administration_route',
            'status', 'status_display', 'assigned_at', 'started_at', 'completed_at',
        ]
        read_only_fields = ['task_id', 'status', 'assigned_at', 'started_at', 'completed_at']


class VeterinaryTaskReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = VeterinaryTaskReport
        fields = [
            'report_id', 'task', 'performed_at', 'medication_used',
            'dose', 'result', 'notes', 'photo',
        ]
        read_only_fields = ['report_id']


# ---------- ВОСПРОИЗВОДСТВО / ЗДОРОВЬЕ / ПРИПЛОД / ФИНАНСЫ / СКЛАД ----------

class BreedingEventSerializer(serializers.ModelSerializer):
    event_type_display = serializers.CharField(source='get_event_type_display', read_only=True)
    animal_tag = serializers.CharField(source='animal.animal_id', read_only=True)

    class Meta:
        model = BreedingEvent
        fields = [
            'event_id', 'animal', 'animal_tag', 'event_type', 'event_type_display',
            'event_date', 'sire_id', 'result', 'expected_calving_date',
            'performed_by', 'notes', 'created_at',
        ]
        read_only_fields = ['event_id', 'created_at']


class AnimalHealthRecordSerializer(serializers.ModelSerializer):
    record_type_display = serializers.CharField(source='get_record_type_display', read_only=True)
    animal_tag = serializers.CharField(source='animal.animal_id', read_only=True)

    class Meta:
        model = AnimalHealthRecord
        fields = [
            'record_id', 'animal', 'animal_tag', 'record_type', 'record_type_display',
            'record_date', 'diagnosis', 'medication_name', 'medication',
            'dose', 'administration_route', 'next_due_date',
            'withdrawal_milk_end', 'withdrawal_meat_end', 'performed_by', 'notes',
        ]
        read_only_fields = ['record_id', 'withdrawal_milk_end', 'withdrawal_meat_end']


class MedicationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Medication
        fields = ['medication_id', 'name', 'withdrawal_milk_days', 'withdrawal_meat_days', 'default_route']


class CalfRecordSerializer(serializers.ModelSerializer):
    animal_tag = serializers.CharField(source='calf.animal_id', read_only=True)

    class Meta:
        model = CalfRecord
        fields = [
            'calf', 'animal_tag', 'birth_date', 'birth_weight_kg',
            'colostrum_ml', 'weaning_date', 'weaning_weight_kg', 'status', 'notes',
        ]


class IndividualMilkYieldSerializer(serializers.ModelSerializer):
    animal_tag = serializers.CharField(source='animal.animal_id', read_only=True)

    class Meta:
        model = IndividualMilkYield
        fields = ['record_id', 'animal', 'animal_tag', 'date', 'milk_kg', 'fat_pct', 'protein_pct', 'scc']
        read_only_fields = ['record_id']


class MilkSaleSerializer(serializers.ModelSerializer):
    total_rub = serializers.ReadOnlyField()
    client = serializers.PrimaryKeyRelatedField(
        queryset=Client.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = MilkSale
        fields = ['sale_id', 'date', 'client', 'quantity_kg', 'price_per_kg_rub',
                  'buyer', 'payment_status', 'invoice_no', 'quality_grade',
                  'quality_bonus_rub', 'quality_penalty_rub', 'notes', 'total_rub']
        read_only_fields = ['sale_id']


class LivestockSaleSerializer(serializers.ModelSerializer):
    client = serializers.PrimaryKeyRelatedField(
        queryset=Client.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = LivestockSale
        fields = ['sale_id', 'animal', 'animal_tag', 'client', 'date', 'price_rub', 'buyer', 'notes']
        read_only_fields = ['sale_id']


class ExpenseSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(source='get_category_display', read_only=True)

    class Meta:
        model = Expense
        fields = ['expense_id', 'date', 'category', 'category_display', 'amount_rub', 'note', 'created_by']
        read_only_fields = ['expense_id']


class SupplyCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = SupplyCategory
        fields = ['id', 'name', 'description']


class SupplyItemSerializer(serializers.ModelSerializer):
    category = SupplyCategorySerializer(read_only=True)
    category_id = serializers.IntegerField(write_only=True)
    current_quantity = serializers.ReadOnlyField()
    is_low = serializers.ReadOnlyField()

    class Meta:
        model = SupplyItem
        fields = ['item_id', 'name', 'category', 'category_id', 'unit', 'min_threshold',
                  'current_quantity', 'is_low']


class SupplyTransactionSerializer(serializers.ModelSerializer):
    item = SupplyItemSerializer(read_only=True)
    item_id = serializers.IntegerField(write_only=True)

    class Meta:
        model = SupplyTransaction
        fields = ['transaction_id', 'item', 'item_id', 'operation', 'quantity', 'document', 'timestamp']
        read_only_fields = ['transaction_id', 'timestamp']


class DeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Device
        fields = ['id', 'device_id', 'platform', 'operator_name', 'user', 'last_seen', 'registered_at']
        read_only_fields = ['id', 'last_seen', 'registered_at']


class LactationSerializer(serializers.ModelSerializer):
    animal_tag = serializers.CharField(source='animal.animal_id', read_only=True)
    days_in_milk = serializers.ReadOnlyField()

    class Meta:
        model = Lactation
        fields = ['lactation_id', 'animal', 'animal_tag', 'lactation_number', 'calving_date',
                  'dry_off_date', 'expected_calving_date', 'status', 'calf_gender', 'dystocia',
                  'peak_yield_kg', 'peak_date', 'days_in_milk']


class MilkTestDaySerializer(serializers.ModelSerializer):
    animal_tag = serializers.CharField(source='animal.animal_id', read_only=True)

    class Meta:
        model = MilkTestDay
        fields = ['record_id', 'animal', 'animal_tag', 'lactation', 'test_date',
                  'milk_kg', 'fat_pct', 'protein_pct', 'lactose_pct', 'scc']


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = ['supplier_id', 'name', 'contact_person', 'phone', 'email', 'note']


class ClientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Client
        fields = ['client_id', 'name', 'client_type', 'contact_person', 'phone', 'email', 'note']


class AnimalMoveSerializer(serializers.ModelSerializer):
    animal_tag = serializers.CharField(source='animal.animal_id', read_only=True)

    class Meta:
        model = AnimalMove
        fields = ['move_id', 'animal', 'animal_tag', 'from_section', 'to_section', 'move_date', 'reason']


class FarmConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = FarmConfig
        fields = ['config_id', 'farm_name', 'default_lactation_length_days', 'dry_period_length_days',
                  'voluntary_waiting_period_days', 'gestation_length_days', 'heat_detection_interval_days',
                  'scc_threshold', 'milk_unit', 'default_milk_price_rub',
                  'mixer_terminal_enabled', 'mixer_terminal_api_token', 'mixer_terminal_auto_complete']