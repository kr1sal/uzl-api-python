"""Ошибки библиотеки: сетевые и ошибки API."""

from __future__ import annotations

from typing import Optional


class UzlError(Exception):
    """Базовая ошибка библиотеки."""


class ConnectionFailed(UzlError):
    """Не удалось связаться с сервером или он не ответил вовремя."""


class ApiError(UzlError):
    """Сервер ответил ошибкой: `status` - код HTTP, `code` - код ошибки API для программ,
    `message` - текст для людей, `retry_after` - через сколько секунд повторить (если сервер сказал)."""

    def __init__(self, status: int, code: str, message: str, retry_after: Optional[float] = None):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


class Unauthorized(ApiError):
    """401: нет токена или он недействителен."""


class Forbidden(ApiError):
    """403: у ключа или аккаунта нет права."""


class NotFound(ApiError):
    """404: такого нет."""


class Conflict(ApiError):
    """409: конфликт состояния."""


class RateLimited(ApiError):
    """429: слишком много запросов."""


_BY_STATUS = {401: Unauthorized, 403: Forbidden, 404: NotFound, 409: Conflict, 429: RateLimited}


def error_for(status: int, code: str, message: str, retry_after: Optional[float]) -> ApiError:
    return _BY_STATUS.get(status, ApiError)(status, code, message, retry_after)
