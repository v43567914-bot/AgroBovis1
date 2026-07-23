"""Очистка старых данных, чтобы БД не раздувалась со временем.

Запуск:
    python manage.py cleanup
    python manage.py cleanup --days 90   # переопределить глубину хранения
    python manage.py cleanup --dry-run  # только показать, что будет удалено
"""
from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta

from core.models import (
    Notification,
    QueuedFeedingReport,
    DispensingLog,
)


class Command(BaseCommand):
    help = "Удаляет устаревшие уведомления, обработанные отчёты и старые логи кормления."

    def add_arguments(self, parser):
        parser.add_argument(
            '--days', type=int, default=180,
            help='Глубина хранения в днях (по умолчанию 180).',
        )
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Не удалять, только вывести количество затрагиваемых записей.',
        )

    def handle(self, *args, **options):
        days = options['days']
        dry = options['dry_run']
        cutoff = timezone.now() - timedelta(days=days)

        # Прочитанные уведомления старше cutoff.
        old_notifications = Notification.objects.filter(
            is_read=True, created_at__lt=cutoff
        )
        n_notifications = old_notifications.count()

        # Обработанные/ошибочные отчёты из очереди старше cutoff.
        old_reports = QueuedFeedingReport.objects.filter(
            status__in=['processed', 'error'], created_at__lt=cutoff
        )
        n_reports = old_reports.count()

        # Логи кормления старше cutoff (исторические отклонения уже
        # агрегированы в TaskAssignment/OperatorPerformance).
        old_logs = DispensingLog.objects.filter(timestamp__lt=cutoff)
        n_logs = old_logs.count()

        if dry:
            self.stdout.write(
                self.style.WARNING(
                    f"[dry-run] Будет удалено: уведомлений={n_notifications}, "
                    f"отчётов={n_reports}, логов кормления={n_logs} "
                    f"(старше {days} дней)."
                )
            )
            return

        deleted = 0
        if n_notifications:
            deleted += old_notifications.delete()[0]
        if n_reports:
            deleted += old_reports.delete()[0]
        if n_logs:
            deleted += old_logs.delete()[0]

        self.stdout.write(
            self.style.SUCCESS(f"Очищено записей: {deleted}.")
        )
