"""Verify the signature on webhook deliveries.

Every delivery carries ``X-Encardata-Signature: t=<unix seconds>,v1=<hex>``
where ``v1 = HMAC-SHA256(secret, "<t>.<raw body>")``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import Any, Optional, Union

_HEADER = re.compile(r"^t=(\d+),v1=([0-9a-f]{64})$")


class SignatureError(ValueError):
    """The signature header is missing, malformed, stale or does not match."""


def sign(secret: str, body: Union[bytes, str], timestamp: Optional[int] = None) -> str:
    """Build a signature header, the same way encardata.com does (useful in tests)."""
    ts = int(time.time()) if timestamp is None else int(timestamp)
    raw = body.encode() if isinstance(body, str) else body
    mac = hmac.new(secret.encode(), str(ts).encode() + b"." + raw, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify_signature(
    secret: str,
    body: Union[bytes, str],
    header: Optional[str],
    tolerance: int = 300,
    now: Optional[float] = None,
) -> bool:
    """Return True when ``header`` is a valid, fresh signature of ``body``.

    Pass the raw request body exactly as received, before any JSON parsing.
    ``tolerance`` is the accepted clock difference in seconds (replay guard).
    """
    if not header:
        return False
    m = _HEADER.match(header.strip())
    if not m:
        return False
    ts = int(m.group(1))
    current = time.time() if now is None else now
    if abs(current - ts) > tolerance:
        return False
    raw = body.encode() if isinstance(body, str) else body
    expected = hmac.new(secret.encode(), m.group(1).encode() + b"." + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, m.group(2))


def parse_webhook(
    secret: str,
    body: Union[bytes, str],
    header: Optional[str],
    tolerance: int = 300,
) -> Any:
    """Verify the signature and return the decoded ``WebhookBatch``.

    Raises :class:`SignatureError` when the signature is not valid.
    """
    if not verify_signature(secret, body, header, tolerance=tolerance):
        raise SignatureError("invalid X-Encardata-Signature")
    return json.loads(body)
