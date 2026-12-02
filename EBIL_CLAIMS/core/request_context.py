"""Per-request values that logging needs (request ID, user ID)."""
import contextvars

request_id_var = contextvars.ContextVar('request_id', default='-')
user_id_var = contextvars.ContextVar('user_id', default=None)


def current_request_id():
    return request_id_var.get()
