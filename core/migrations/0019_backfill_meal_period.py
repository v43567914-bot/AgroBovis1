from django.db import migrations


def _compute_meal_period(time_of_day):
    if time_of_day is None:
        return 'unknown'
    hour = time_of_day.hour
    if hour < 12:
        return 'morning'
    if hour < 17:
        return 'day'
    return 'evening'


def backfill_meal_period(apps, schema_editor):
    FeedingExecution = apps.get_model('core', 'FeedingExecution')
    qs = FeedingExecution.objects.filter(meal_period='unknown').select_related(
        'task__plan__schedule'
    )
    updated = []
    for execution in qs:
        schedule = None
        try:
            if execution.task and execution.task.plan and execution.task.plan.schedule:
                schedule = execution.task.plan.schedule
        except Exception:
            schedule = None
        execution.meal_period = _compute_meal_period(getattr(schedule, 'time_of_day', None)) if schedule else 'unknown'
        updated.append(execution)
    if updated:
        FeedingExecution.objects.bulk_update(updated, ['meal_period'], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0017_remove_duplicate_constraint_and_fields'),
    ]

    operations = [
        migrations.RunPython(backfill_meal_period, reverse_code=migrations.RunPython.noop),
    ]
