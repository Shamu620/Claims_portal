"""Structured JSON logs. Every line carries the request ID (and user ID)."""
import datetime
import json
import logging

from .request_context import request_id_var, user_id_var

_STANDARD_ATTRS = set(vars(logging.makeLogRecord({}))) | {'message', 'asctime', 'request_id', 'user_id'}


class RequestContextFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id_var.get()
        record.user_id = user_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            'ts': datetime.datetime.fromtimestamp(record.created, datetime.UTC).isoformat(timespec='milliseconds'),
            'level': record.levelname,
            'logger': record.name,
            'msg': record.getMessage(),
            'request_id': getattr(record, 'request_id', '-'),
        }
        user_id = getattr(record, 'user_id', None)
        if user_id is not None:
            payload['user_id'] = user_id
        # Any `extra={...}` values that are JSON-friendly.
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and not key.startswith('_'):
                if isinstance(value, (str, int, float, bool)) or value is None:
                    payload[key] = value
        if record.exc_info:
            payload['exc'] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, separators=(',', ':'), default=str)
