from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0015_dispensinglog_source_dispensinglog_terminal_id_and_more'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='taskassignment',
            name='unique_plan_taskassignment',
        ),
        migrations.AddConstraint(
            model_name='taskassignment',
            constraint=models.UniqueConstraint(
                fields=('plan', 'operator'),
                name='unique_plan_operator_taskassignment',
            ),
        ),
    ]
