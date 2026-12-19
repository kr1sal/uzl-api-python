"""Клиент API: запросы, ошибки, повторы, страницы и вход по ключу или от имени аккаунта."""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterator, List, Optional

from . import __version__
from .errors import ApiError, ConnectionFailed, UzlError, error_for
from .types import ApiKey, Build, CreatedApiKey, Post, Season

#: Методы, которые безопасно повторять после сбоя: результат тот же.
_SAFE_METHODS = ("GET", "HEAD", "PUT", "DELETE")
_RETRY_STATUSES = (502, 503, 504)


class Client:
    """Клиент открытого API.

    ``Client(url, key="uzl_ak_...")`` - по ключу API; ``Client.login(url, ник, пароль)`` - от имени
    аккаунта (токены обновляются сами). ``retries`` - сколько раз повторять запрос после сбоя
    связи, 502-504 и 429; POST повторяется, только если задан ``Idempotency-Key``
    (429 повторяется всегда: сервер отклонил запрос, не выполнив его).
    """

    def __init__(
        self,
        base_url: str,
        key: Optional[str] = None,
        *,
        token: Optional[str] = None,
        timeout: float = 30.0,
        retries: int = 3,
        backoff: float = 0.5,
        max_wait: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api = base_url.rstrip("/") + "/api/v1"
        self._bearer = key or token
        self._refresh_token: Optional[str] = None
        self._timeout = timeout
        self._retries = retries
        self._backoff = backoff
        self._max_wait = max_wait
        self._sleep = sleep

    def __repr__(self) -> str:  # секрет в журналы и отладчик не попадает
        return f"Client({self._api!r})"

    @classmethod
    def login(cls, base_url: str, name: str, password: str, **options: Any) -> "Client":
        """Входит от имени аккаунта: токен доступа обновляется сам, когда истекает."""
        client = cls(base_url, **options)
        client._start_session("/sessions", {"name": name, "password": password})
        return client

    def _start_session(self, path: str, body: Dict[str, Any]) -> None:
        session = self.request("POST", path, body=body, auth=False)
        self._bearer = session["access_token"]
        self._refresh_token = session["refresh_token"]

    # -- запросы ------------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        body: Any = None,
        headers: Optional[Dict[str, str]] = None,
        auth: bool = True,
    ) -> Any:
        """Выполняет запрос и возвращает разобранный JSON (для 204 - ``None``).
        Ошибки API - ``ApiError`` и наследники, сеть - ``ConnectionFailed``."""
        url = self._api + path
        if params:
            query = {k: v for k, v in params.items() if v is not None}
            if query:
                url += "?" + urllib.parse.urlencode(query)
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        sent = {"Accept": "application/json", "User-Agent": f"uzl-api-python/{__version__}"}
        if data is not None:
            sent["Content-Type"] = "application/json"
        sent.update(headers or {})
        repeatable = method in _SAFE_METHODS or "Idempotency-Key" in sent
        attempt = 0
        refreshed = False
        while True:
            if auth and self._bearer:
                sent["Authorization"] = "Bearer " + self._bearer
            try:
                status, reply_headers, payload = self._send(method, url, data, sent)
            except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as error:
                if repeatable and attempt < self._retries:
                    self._wait(attempt, None)
                    attempt += 1
                    continue
                raise ConnectionFailed(f"{method} {path}: {error}") from None
            if status == 401 and auth and self._refresh_token and not refreshed:
                refreshed = True
                self._renew()
                continue
            if status == 429 and attempt < self._retries:
                self._wait(attempt, _retry_after(reply_headers))
                attempt += 1
                continue
            if status in _RETRY_STATUSES and repeatable and attempt < self._retries:
                self._wait(attempt, _retry_after(reply_headers))
                attempt += 1
                continue
            if status >= 400:
                raise _api_error(status, reply_headers, payload)
            return json.loads(payload) if payload else None

    def _send(self, method: str, url: str, data: Optional[bytes], headers: Dict[str, str]):
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            with error:  # закрыть ответ: иначе соединение и файл остаются открытыми
                return error.code, error.headers, error.read()

    def _wait(self, attempt: int, retry_after: Optional[float]) -> None:
        pause = retry_after if retry_after is not None else self._backoff * (2 ** attempt)
        self._sleep(min(pause, self._max_wait))

    def _renew(self) -> None:
        try:
            self._start_session("/sessions/refresh", {"refresh_token": self._refresh_token})
        except ApiError as error:
            raise UzlError(f"не удалось обновить вход: {error.message}") from error

    # -- страницы -----------------------------------------------------------

    def pages(
        self,
        path: str,
        field: str,
        *,
        limit: int = 100,
        params: Optional[Dict[str, Any]] = None,
        cursor: str = "next_after",
    ) -> Iterator[Dict[str, Any]]:
        """Перебирает элементы списка по страницам: ``field`` - имя списка в ответе, ``cursor`` -
        поле с местом следующей страницы (``next_after``, у ленты новостей ``next``)."""
        query = dict(params or {})
        query["limit"] = limit
        while True:
            page = self.request("GET", path, params=query)
            yield from page[field]
            after = page.get(cursor)
            if not after:
                return
            query["after"] = after

    # -- методы -------------------------------------------------------------

    def health(self) -> bool:
        return self.request("GET", "/health", auth=False).get("status") == "ok"

    def seasons(self) -> List[Season]:
        """Все сезоны (без входа)."""
        return list(self.pages("/seasons", "seasons"))

    def news(self, season: Optional[int] = None, *, drafts: bool = False) -> Iterator[Post]:
        """Новости сезона, новые первыми. ``drafts`` - вместе с черновиками (нужно право ``news.write``)."""
        path = "/news/all" if drafts else "/news"
        return self.pages(path, "posts", limit=50, params={"season": season}, cursor="next")  # type: ignore[return-value]

    def create_news(
        self,
        *,
        season: int,
        title: str,
        date: str,
        body: str = "",
        image: Optional[str] = None,
        published: bool = False,
        idempotency_key: Optional[str] = None,
    ) -> Post:
        """Создает новость (право ``news.write``). Дата - ``ГГГГ-ММ-ДД``, ``image`` - sha256 загруженной
        картинки. С ``idempotency_key`` запрос можно повторять: дубля не будет."""
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        return self.request(
            "POST", "/news", headers=headers,
            body={"season": season, "title": title, "body": body, "image": image, "date": date, "published": published},
        )

    def update_news(self, post_id: int, *, season: int, title: str, date: str, body: str = "",
                    image: Optional[str] = None, published: bool = False) -> Post:
        """Меняет новость целиком (PUT)."""
        return self.request(
            "PUT", f"/news/{post_id}",
            body={"season": season, "title": title, "body": body, "image": image, "date": date, "published": published},
        )

    def delete_news(self, post_id: int) -> None:
        self.request("DELETE", f"/news/{post_id}")

    def builds(self) -> List[Build]:
        """Сборки (право ``builds.write``)."""
        return list(self.pages("/builds", "builds"))

    def servers(self) -> List[Dict[str, Any]]:
        """Серверы (право ``servers.write``)."""
        return list(self.pages("/servers", "servers"))

    def api_keys(self) -> List[ApiKey]:
        """Ключи API (только аккаунт админа)."""
        return list(self.pages("/api-keys", "keys"))

    def create_api_key(self, name: str, permissions: List[str], expires_at: Optional[str] = None) -> CreatedApiKey:
        """Создает ключ; поле ``key`` ответа - единственный раз, когда он виден."""
        return self.request("POST", "/api-keys", body={"name": name, "permissions": permissions, "expires_at": expires_at})

    def revoke_api_key(self, key_id: int) -> None:
        self.request("DELETE", f"/api-keys/{key_id}")


def _retry_after(headers: Any) -> Optional[float]:
    value = headers.get("Retry-After") if headers else None
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:
        return None


def _api_error(status: int, headers: Any, payload: bytes) -> ApiError:
    code, message = "unknown", payload.decode("utf-8", "replace")[:200] or f"HTTP {status}"
    try:
        error = json.loads(payload)["error"]
        code, message = str(error["code"]), str(error["message"])
    except (ValueError, KeyError, TypeError):
        pass
    return error_for(status, code, message, _retry_after(headers))
