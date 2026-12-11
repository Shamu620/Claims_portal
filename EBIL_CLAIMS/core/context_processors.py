from django.conf import settings
from django.utils.functional import SimpleLazyObject

from .permissions import allowed_actions, role_of


def _initials(user):
    first = (user.first_name or '').strip()[:1].upper()
    last = (user.last_name or '').strip()[:1].upper()
    return (first + last) or user.username[:2].upper()


def portal(request):
    """Shell data for every page. Everything is lazy: a value costs a query only
    if the template actually uses it."""
    user = getattr(request, 'user', None)
    context = {
        'request_id': getattr(request, 'request_id', ''),
        'idle_timeout_seconds': settings.IDLE_TIMEOUT_SECONDS,
        'is_htmx': request.headers.get('HX-Request') == 'true',
    }
    if user is None or not user.is_authenticated:
        return context

    def prefs():
        from .models import UserPreference
        return UserPreference.for_user(user)

    def unread():
        from .models import Notification
        return Notification.objects.filter(user=user, read_at__isnull=True).count()

    def counts():
        from claim_handling.queries import pending_category_counts
        return pending_category_counts()

    def saved_views():
        return list(user.saved_views.all()[:20])

    context.update({
        'perms_portal': SimpleLazyObject(lambda: allowed_actions(user)),
        'portal_role': SimpleLazyObject(lambda: role_of(user) or ('Superuser' if user.is_superuser else 'User')),
        'user_initials': _initials(user),
        'user_display_name': (f'{user.first_name} {user.last_name}'.strip() or user.username),
        'prefs': SimpleLazyObject(prefs),
        'unread_notifications': SimpleLazyObject(unread),
        'nav_counts': SimpleLazyObject(counts),
        'saved_views': SimpleLazyObject(saved_views),
    })
    return context
