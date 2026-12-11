import logging

from .models import AuditLog
from .request_context import current_request_id

logger = logging.getLogger('core.audit')


def display_name(user):
    if user is None or not getattr(user, 'is_authenticated', False):
        return 'system'
    full = f'{user.first_name} {user.last_name}'.strip()
    return f'{full} ({user.username})' if full else user.username


def record(actor, action, target, details=None, target_type=None):
    """Write one audit entry. `target` may be a model instance or a string."""
    rid = current_request_id()
    entry = AuditLog.objects.create(
        actor=actor if getattr(actor, 'is_authenticated', False) else None,
        actor_display=display_name(actor),
        action=action,
        target_type=target_type or (target._meta.model_name if hasattr(target, '_meta') else 'other'),
        target_id=str(getattr(target, 'pk', '') or ''),
        target_display=str(target)[:200],
        details=details or {},
        request_id='' if rid == '-' else rid,
    )
    logger.info('audit %s %s %s', entry.actor_display, action, entry.target_display)
    return entry
