"""Background jobs (django.tasks). With TASKS_BACKEND=database they run in the
`manage.py db_worker` process; otherwise they run immediately in-process."""
import datetime
import logging

from django.http import QueryDict
from django.tasks import task
from django.utils import timezone

logger = logging.getLogger(__name__)


@task()
def refresh_report_summary(months):
    from .reports import rebuild_summary
    rebuild_summary([datetime.date.fromisoformat(m) for m in months])


@task()
def rebuild_all_report_summaries():
    from .reports import rebuild_summary
    rebuild_summary()


@task()
def run_export(job_id):
    from core.models import Notification

    from . import exports, queries
    from .models import ExportJob

    job = ExportJob.objects.filter(pk=job_id).select_related('user').first()
    if job is None or job.state not in (ExportJob.State.QUEUED, ExportJob.State.RUNNING):
        return
    ExportJob.objects.filter(pk=job.pk).update(state=ExportJob.State.RUNNING)
    try:
        params = queries.ListParams.from_request(QueryDict(job.query.get('qs', '')),
                                                 default_status=job.query.get('default_status', 'Pending'))
        qs = queries.filtered_queryset(params, job.user)
        content, count = exports.claims_workbook(qs, params.category)
        name = exports.file_name(job.query.get('prefix', 'Claims_Report'))
        exports.save_job_file(job, content, name)
        job.row_count = count
        job.state = ExportJob.State.DONE
        job.finished_at = timezone.now()
        job.save()
        Notification.objects.create(user=job.user, kind=Notification.Kind.EXPORT,
                                    message=f'Your export "{name}" ({count} rows) is ready.',
                                    url=f'/Home/exports/{job.pk}/download/')
    except Exception:
        logger.exception('Export job %s failed', job.pk)
        ExportJob.objects.filter(pk=job.pk).update(state=ExportJob.State.FAILED, finished_at=timezone.now(),
                                                   error='The export could not be generated. Please try again.')
