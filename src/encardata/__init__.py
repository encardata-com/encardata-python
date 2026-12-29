"""encardata: Encar.com (Korea) used-car listings as JSON.

Python client for https://encardata.com, an independent Encar API (not affiliated with Encar).
"""

__version__ = "0.1.0"

from .client import DEFAULT_BASE_URL, Encardata  # noqa: E402
from .errors import (  # noqa: E402
    AuthenticationError,
    CursorExpiredError,
    EncardataError,
    NotFoundError,
    PlanError,
    RateLimitError,
    ValidationError,
)
from .webhooks import SignatureError, parse_webhook, verify_signature  # noqa: E402

__all__ = [
    "Encardata",
    "DEFAULT_BASE_URL",
    "EncardataError",
    "AuthenticationError",
    "PlanError",
    "RateLimitError",
    "NotFoundError",
    "ValidationError",
    "CursorExpiredError",
    "SignatureError",
    "verify_signature",
    "parse_webhook",
    "__version__",
]
