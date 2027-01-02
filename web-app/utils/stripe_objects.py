"""Reading fields from Stripe API objects.

stripe-python 12+ objects (PaymentIntent, Session, Account...) are no longer
dicts: ``obj.get("x")`` raises AttributeError ("'get' is a dict method").
Production installs the newest stripe from requirements, so read fields with
``stripe_get`` instead, which works on Stripe objects and plain dicts alike
(tests mock Stripe with dicts).
"""

from typing import Any


def stripe_get(obj: Any, key: str, default: Any = None) -> Any:
    """obj[key] for a Stripe object or dict; default when missing or obj is None."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    try:
        value = obj[key]
    except (KeyError, IndexError, TypeError, AttributeError):
        return default
    return default if value is None else value


def stripe_id(value: Any) -> str | None:
    """An id from a field that is either an id string or an expanded object."""
    if value is None or isinstance(value, str):
        return value
    return stripe_get(value, "id")
