"""Scheduled jobs. Safe to run as often as you like (e.g. hourly from cron or the
docker-compose `scheduler` service): each daily job runs at most once per day,
tracked in core.JobRun.

  nightly  - rebuild the report summary, notify handlers about claims that crossed
             15 days pending, prune old export files and notifications
  digest   - optional daily email digest for users who switched it on
"""
import datetime
import logging

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from claim_handling.models import DAYS_DANGER, Claim, ExportJob, Status
from core.models import JobRun, Notification, UserPreference

logger = logging.getLogger('claim_handling.jobs')

EXPORT_RETENTION_DAYS = 7
NOTIFICATION_RETENTION_DAYS = 90


def _claim(name, today):
    """Return True (and record the run) if job `name` has not run today."""
    with transaction.atomic():
        run = JobRun.objects.select_for_update().filter(name=name).first()
        if run is not None and run.last_run_date >= today:
            return False
        JobRun.objects.update_or_create(name=name, defaults={'last_run_at': timezone.now(), 'last_run_date': today})
    return True


def overdue_notifications(today):
    cutoff = today - datetime.timedelta(days=DAYS_DANGER)
    rows = (Claim.objects.filter(status=Status.PENDING, intimation_date__lt=cutoff, handler__user__isnull=False)
            .values_list('pk', 'name_of_insured', 'handler__user_id'))
    existing = set(Notification.objects.filter(kind=Notification.Kind.OVERDUE)
                   .values_list('user_id', 'claim_id'))
    new = [Notification(user_id=uid, kind=Notification.Kind.OVERDUE, claim_id=pk,
                        message=f'Claim #{pk} ({name}) has been pending for more than {DAYS_DANGER} days.',
                        url=f'/Home/claims/all/?open={pk}')
           for pk, name, uid in rows if (uid, pk) not in existing]
    Notification.objects.bulk_create(new, ignore_conflicts=True)
    return len(new)


def prune(now):
    old_jobs = ExportJob.objects.filter(created_at__lt=now - datetime.timedelta(days=EXPORT_RETENTION_DAYS))
    removed = 0
    for job in old_jobs:
        if job.file:
            try:
                job.file.delete(save=False)
            except Exception:
                logger.exception('Could not delete export file %s', job.file.name)
        job.delete()
        removed += 1
    notes, _ = Notification.objects.filter(
        created_at__lt=now - datetime.timedelta(days=NOTIFICATION_RETENTION_DAYS)).delete()
    return removed, notes


def send_digests(today):
    from core.tasks import send_email

    users = [p.user for p in UserPreference.objects.select_related('user')
             if p.data.get('digest') and p.user.is_active and p.user.email]
    if not users:
        return 0
    cutoff = today - datetime.timedelta(days=DAYS_DANGER)
    sent = 0
    for user in users:
        mine = Claim.objects.filter(status=Status.PENDING, handler__user=user).aggregate(
            total=Count('id'), over=Count('id', filter=Q(intimation_date__lt=cutoff)))
        unread = Notification.objects.filter(user=user, read_at__isnull=True).count()
        body = (f'Hello {user.first_name or user.username},\n\n'
                f'Pending claims assigned to you: {mine["total"]}\n'
                f'Of which over {DAYS_DANGER} days: {mine["over"]}\n'
                f'Unread notifications: {unread}\n\n'
                'Open the Claims portal for details. You can switch this email off in Settings.\n')
        send_email.enqueue('Your daily claims digest', body, [user.email])
        sent += 1
    return sent


class Command(BaseCommand):
    help = 'Run the scheduled jobs that are due (idempotent).'

    def handle(self, *args, **options):
        now = timezone.now()
        today = timezone.localdate()
        if _claim('nightly', today):
            from claim_handling.reports import rebuild_summary
            rows = rebuild_summary()
            notified = overdue_notifications(today)
            jobs, notes = prune(now)
            self.stdout.write(f'nightly: summary {rows} rows, {notified} overdue notifications, '
                              f'pruned {jobs} exports and {notes} notifications')
        if _claim('digest', today):
            try:
                self.stdout.write(f'digest: {send_digests(today)} emails queued')
            except ImportError:
                self.stdout.write('digest: skipped (user_accounts.tasks.send_email not available)')
