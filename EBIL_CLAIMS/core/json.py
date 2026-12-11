"""Compact JSON for DRF responses and plain JsonResponse views.

Uses the standard library. (orjson was dropped in Dec 2026: versions up to
3.13.0 have unfixed memory-safety bugs, PYSEC-2026-4403..4406.)
"""
import datetime
import decimal
import json
import uuid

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


def _key(key):
    """Dict keys the stdlib cannot handle (dates, UUIDs, lazy strings) become strings."""
    if key is None or isinstance(key, (str, int, float, bool)):
        return key
    return _default(key) if not isinstance(key, (set, frozenset)) else str(key)


def _string_keys(data):
    if isinstance(data, dict):
        return {_key(k): _string_keys(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [_string_keys(v) for v in data]
    return data


def dumps(data):
    """Serialize to compact UTF-8 bytes."""
    try:
        text = json.dumps(data, default=_default, ensure_ascii=False, separators=(',', ':'))
    except TypeError:
        # Usually a non-string dict key; normalise keys and retry once.
        text = json.dumps(_string_keys(data), default=_default, ensure_ascii=False, separators=(',', ':'))
    return text.encode('utf-8')


class JSONRenderer(BaseRenderer):
    media_type = 'application/json'
    format = 'json'
    charset = None

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if data is None:
            return b''
        return dumps(data)


class FastJsonResponse(HttpResponse):
    """Drop-in for JsonResponse(dict) with the same encoder as the API."""

    def __init__(self, data, status=200, **kwargs):
        kwargs.setdefault('content_type', 'application/json')
        super().__init__(content=dumps(data), status=status, **kwargs)
