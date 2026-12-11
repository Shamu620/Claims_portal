import json

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse


def portal_login_required(view):
    return login_required(view, login_url='login_page')


def is_htmx(request):
    return request.headers.get('HX-Request') == 'true'


def htmx_target(request):
    return request.headers.get('HX-Target', '') if is_htmx(request) else ''


def wants_partial(request, target_id):
    """True for htmx requests that only need one region (not boosted page loads)."""
    return is_htmx(request) and request.headers.get('HX-Boosted') != 'true' and htmx_target(request) == target_id


def trigger(response, **events):
    """Add HX-Trigger events (merged with any already set)."""
    existing = response.get('HX-Trigger')
    data = json.loads(existing) if existing else {}
    data.update(events)
    response['HX-Trigger'] = json.dumps(data)
    return response


def toast(response, message, type='success', title='', actions=None):
    payload = {'type': type, 'message': message}
    if title:
        payload['title'] = title
    if actions:
        payload['actions'] = actions
    return trigger(response, toast=payload)


def empty(status=204):
    return HttpResponse(status=status)
