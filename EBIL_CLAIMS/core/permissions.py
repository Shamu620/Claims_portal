"""The one place that decides who may do what.

Every view, API and template asks `can(user, Action.X)`. To change the role
model (for example, to let Sub-Admins reopen claims), edit ROLE_ACTIONS below;
nothing else needs to change.
"""
from enum import StrEnum
from functools import wraps

from django.core.exceptions import ObjectDoesNotExist
from django.db import models
from django.http import JsonResponse
from django.shortcuts import render
from rest_framework.permissions import BasePermission


class Role(models.TextChoices):
    ADMIN = 'Admin', 'Admin'
    SUB_ADMIN = 'Sub-Admin', 'Sub-Admin'
    VIEWER = 'Viewer', 'Viewer (read-only)'


class Action(StrEnum):
    VIEW = 'view'                  # see claims, dashboard and reports
    EXPORT = 'export'              # download XLSX files
    CREATE = 'create'              # lodge a new claim
    EDIT = 'edit'                  # edit a claim's fields
    CLOSE = 'close'                # Pending -> Closed
    REOPEN = 'reopen'              # Closed -> Pending (needs a reason)
    DELETE = 'delete'              # soft-delete a claim
    BULK = 'bulk'                  # bulk assign / change sub-status
    IMPORT = 'import'              # Excel import
    MANAGE_USERS = 'manage_users'  # user management
    MANAGE_LISTS = 'manage_lists'  # branches, handlers, underwriters...


_READ = {Action.VIEW, Action.EXPORT}
_WRITE = _READ | {Action.CREATE, Action.EDIT, Action.CLOSE}

ROLE_ACTIONS = {
    Role.VIEWER: frozenset(_READ),
    Role.SUB_ADMIN: frozenset(_WRITE),
    Role.ADMIN: frozenset(Action),
}


def role_of(user):
    """The user's portal role ('Admin' / 'Sub-Admin' / 'Viewer') or None."""
    if not getattr(user, 'is_authenticated', False):
        return None
    try:
        return user.more_user_details.role
    except (ObjectDoesNotExist, AttributeError):
        return None


def can(user, action):
    if not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return False
    if user.is_superuser:
        return True
    role = role_of(user)
    return role is not None and Action(action) in ROLE_ACTIONS.get(role, ())


def allowed_actions(user):
    return {a.value for a in Action if can(user, a)}


def is_admin(user):
    return can(user, Action.MANAGE_USERS)


class Allows(BasePermission):
    """DRF permission: `permission_classes=[Allows.to(Action.EDIT)]`."""
    action = Action.VIEW

    @classmethod
    def to(cls, action):
        return type(f'Allows_{action}', (cls,), {'action': Action(action),
                                                 'message': DENIED_MESSAGES.get(Action(action), DEFAULT_DENIED)})

    def has_permission(self, request, view):
        return can(request.user, self.action)


DEFAULT_DENIED = 'Your account is not allowed to do this.'
DENIED_MESSAGES = {
    Action.CREATE: 'Your account cannot create claims.',
    Action.EDIT: 'Your account cannot edit claims.',
    Action.CLOSE: 'Your account cannot close claims.',
    Action.REOPEN: 'Only administrators can reopen a closed claim.',
    Action.DELETE: 'Only administrators can delete claims.',
    Action.EXPORT: 'Your account cannot export data.',
    Action.MANAGE_USERS: 'Only administrators can do this.',
    Action.MANAGE_LISTS: 'Only administrators can manage reference lists.',
}


def wants_json(request):
    accept = request.headers.get('Accept', '')
    return ('/api/' in request.path or request.content_type == 'application/json'
            or ('application/json' in accept and 'text/html' not in accept))


def require_action(action):
    """Decorator for plain Django views. Expects login_required to run first."""
    action = Action(action)

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not can(request.user, action):
                message = DENIED_MESSAGES.get(action, DEFAULT_DENIED)
                if wants_json(request):
                    return JsonResponse({'error': message}, status=403)
                return render(request, '403.html', {'message': message}, status=403)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator
