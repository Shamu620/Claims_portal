"""Generic background jobs."""
import logging

from django.core.mail import send_mail
from django.tasks import task

logger = logging.getLogger('core.tasks')


@task()
def send_email(subject, message, recipients):
    """Plain notification email (never put secrets in task arguments)."""
    try:
        send_mail(subject=subject, message=message, from_email=None, recipient_list=list(recipients),
                  fail_silently=False)
        return True
    except Exception:
        logger.exception('Failed to send "%s"', subject)
        return False
