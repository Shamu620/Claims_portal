import logging
import time

from django.conf import settings
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.db.backends.signals import connection_created
from django.dispatch import receiver

logger = logging.getLogger('core.db')
auth_logger = logging.getLogger('core.auth')


def _slow_query_logger(execute, sql, params, many, context):
    started = time.perf_counter()
    try:
        return execute(sql, params, many, context)
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000
        if elapsed_ms >= settings.SLOW_QUERY_MS:
            logger.warning('Slow query (%.0fms): %s', elapsed_ms, sql[:500],
                           extra={'duration_ms': round(elapsed_ms)})


@receiver(connection_created)
def install_slow_query_logger(sender, connection, **kwargs):
    if _slow_query_logger not in connection.execute_wrappers:
        connection.execute_wrappers.append(_slow_query_logger)


@receiver(user_logged_in)
def start_idle_clock(sender, request, user, **kwargs):
    if request is not None and hasattr(request, 'session'):
        request.session['last_activity'] = int(time.time())
    auth_logger.info('Sign-in', extra={'event': 'login', 'uid': user.pk})


@receiver(user_login_failed)
def log_failed_login(sender, credentials, request=None, **kwargs):
    auth_logger.info('Failed sign-in', extra={'event': 'login_failed'})
