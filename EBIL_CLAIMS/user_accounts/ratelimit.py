"""Tiny cache-based rate limiter (fixed window).

Uses Django's default cache. With the default LocMemCache the counters are per
process; configure a shared cache (e.g. Redis or the database cache) when running
several workers if you need exact global limits.
"""
from django.core.cache import cache


def _key(scope, ident):
    return f"ratelimit:{scope}:{ident}"


def is_limited(scope, ident, limit):
    """True if `ident` already reached `limit` hits in the current window."""
    return (cache.get(_key(scope, ident)) or 0) >= limit


def hit(scope, ident, window_seconds):
    """Record one hit and return the new count."""
    key = _key(scope, ident)
    if cache.add(key, 1, timeout=window_seconds):
        return 1
    try:
        return cache.incr(key)
    except ValueError:  # expired between add() and incr()
        cache.set(key, 1, timeout=window_seconds)
        return 1


def reset(scope, ident):
    cache.delete(_key(scope, ident))


def client_ip(request):
    # REMOTE_ADDR only: X-Forwarded-For is client-controlled unless a trusted proxy rewrites it.
    return request.META.get('REMOTE_ADDR', 'unknown')
