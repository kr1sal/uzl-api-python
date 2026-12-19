"""Клиент открытого API United Zabas Launcher."""

__version__ = "0.1.0"

from .client import Client  # noqa: E402
from .errors import (  # noqa: E402
    ApiError, Conflict, ConnectionFailed, Forbidden, NotFound, RateLimited, Unauthorized, UzlError,
)

__all__ = [
    "Client", "ApiError", "Conflict", "ConnectionFailed", "Forbidden", "NotFound", "RateLimited",
    "Unauthorized", "UzlError", "__version__",
]
