"""Fast JSON (orjson) for DRF responses and plain JsonResponse views."""
import datetime
import decimal
import uuid

import orjson
from django.http import HttpResponse
from django.utils.functional import Promise
from rest_framework.renderers import BaseRenderer


def _default(value):
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Promise):
        return str(value)  # lazy translation strings
    if isinstance(value, (set, frozenset)):
        return list(value)
    raise TypeError(f'Object of type {type(value).__name__} is not JSON serializable')


def dumps(data):
    return orjson.dumps(data, default=_default, option=orjson.OPT_NON_STR_KEYS)


class ORJSONRenderer(BaseRenderer):
    media_type = 'application/json'
    format = 'json'
    charset = None

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if data is None:
            return b''
        return dumps(data)


class FastJsonResponse(HttpResponse):
    """Drop-in for JsonResponse(dict) using orjson."""

    def __init__(self, data, status=200, **kwargs):
        kwargs.setdefault('content_type', 'application/json')
        super().__init__(content=dumps(data), status=status, **kwargs)
