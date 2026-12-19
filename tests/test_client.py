import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from uzl_api import (
    ApiError, Client, ConnectionFailed, Forbidden, NotFound, RateLimited, Unauthorized,
)


class Stub:
    """Локальный сервер: отвечает по очереди заранее заданными ответами и запоминает запросы."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode("utf-8") if length else ""
                stub.requests.append(
                    {"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body}
                )
                status, payload, headers = stub.replies.pop(0)
                raw = b"" if payload is None else json.dumps(payload).encode("utf-8")
                self.send_response(status)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = do_DELETE = _handle

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def error(status, code, message, headers=None):
    return status, {"error": {"code": code, "message": message}}, headers


class ClientTest(unittest.TestCase):
    def stub(self, *replies):
        stub = Stub(replies)
        self.addCleanup(stub.close)
        return stub

    def test_create_news_sends_key_and_body(self):
        stub = self.stub((201, {"id": 5, "title": "Запуск"}, None))
        client = Client(stub.url, key="uzl_ak_secret")
        post = client.create_news(season=3, title="Запуск", date="2026-12-28", body="Текст", published=True,
                                  idempotency_key="k1")
        self.assertEqual(post["id"], 5)
        request = stub.requests[0]
        self.assertEqual(request["path"], "/api/v1/news")
        self.assertEqual(request["headers"]["Authorization"], "Bearer uzl_ak_secret")
        self.assertEqual(request["headers"]["Idempotency-Key"], "k1")
        self.assertEqual(json.loads(request["body"])["title"], "Запуск")
        self.assertNotIn("uzl_ak_secret", repr(client))

    def test_errors_are_typed(self):
        stub = self.stub(
            error(404, "post_not_found", "нет такой новости"),
            error(403, "forbidden", "недостаточно прав"),
            error(401, "unauthorized", "нужно войти заново"),
            error(400, "invalid_post", "заголовок слишком длинный"),
        )
        client = Client(stub.url, key="k")
        with self.assertRaises(NotFound) as caught:
            client.delete_news(1)
        self.assertEqual((caught.exception.status, caught.exception.code), (404, "post_not_found"))
        with self.assertRaises(Forbidden):
            client.delete_news(1)
        with self.assertRaises(Unauthorized):
            client.delete_news(1)
        with self.assertRaises(ApiError) as caught:
            client.delete_news(1)
        self.assertEqual(caught.exception.message, "заголовок слишком длинный")

    def test_pages_are_followed(self):
        stub = self.stub(
            (200, {"keys": [{"id": 3}, {"id": 2}], "next_after": "2"}, None),
            (200, {"keys": [{"id": 1}], "next_after": None}, None),
        )
        keys = Client(stub.url, key="k").api_keys()
        self.assertEqual([k["id"] for k in keys], [3, 2, 1])
        self.assertIn("limit=100", stub.requests[0]["path"])
        self.assertIn("after=2", stub.requests[1]["path"])

    def test_news_feed_uses_next_cursor(self):
        stub = self.stub(
            (200, {"posts": [{"id": 2}], "next": "abc"}, None),
            (200, {"posts": [{"id": 1}], "next": None}, None),
        )
        posts = list(Client(stub.url).news(season=3))
        self.assertEqual([p["id"] for p in posts], [2, 1])
        self.assertIn("season=3", stub.requests[0]["path"])
        self.assertIn("after=abc", stub.requests[1]["path"])

    def test_get_is_retried_on_503_but_post_without_key_is_not(self):
        sleeps = []
        stub = self.stub(error(503, "unavailable", "сбой"), (200, {"seasons": [], "next_after": None}, None),
                         error(503, "unavailable", "сбой"))
        client = Client(stub.url, sleep=sleeps.append, backoff=0.5)
        self.assertEqual(client.seasons(), [])
        self.assertEqual(sleeps, [0.5])
        with self.assertRaises(ApiError) as caught:
            client.create_news(season=1, title="x", date="2026-12-28")
        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(len(stub.requests), 3)

    def test_post_with_idempotency_key_is_retried(self):
        stub = self.stub(error(502, "bad_gateway", "сбой"), (201, {"id": 7}, None))
        client = Client(stub.url, sleep=lambda _: None)
        post = client.create_news(season=1, title="x", date="2026-12-28", idempotency_key="k")
        self.assertEqual(post["id"], 7)
        self.assertEqual(len(stub.requests), 2)

    def test_rate_limit_waits_for_retry_after(self):
        sleeps = []
        stub = self.stub(error(429, "too_many_requests", "много", {"Retry-After": "2"}), (204, None, None))
        Client(stub.url, key="k", sleep=sleeps.append).delete_news(1)
        self.assertEqual(sleeps, [2.0])

    def test_rate_limit_gives_up_after_retries(self):
        stub = self.stub(*[error(429, "too_many_requests", "много", {"Retry-After": "1"})] * 3)
        client = Client(stub.url, key="k", retries=2, sleep=lambda _: None)
        with self.assertRaises(RateLimited) as caught:
            client.delete_news(1)
        self.assertEqual(caught.exception.retry_after, 1.0)
        self.assertEqual(len(stub.requests), 3)

    def test_account_login_refreshes_expired_token(self):
        stub = self.stub(
            (200, {"access_token": "uzl_at_1", "refresh_token": "uzl_rt_1", "account": {}}, None),
            error(401, "unauthorized", "нужно войти заново"),
            (200, {"access_token": "uzl_at_2", "refresh_token": "uzl_rt_2", "account": {}}, None),
            (200, {"keys": [], "next_after": None}, None),
        )
        client = Client.login(stub.url, "Kr1saL", "password1")
        self.assertEqual(client.api_keys(), [])
        paths = [r["path"] for r in stub.requests]
        self.assertEqual(paths[0], "/api/v1/sessions")
        self.assertEqual(paths[2], "/api/v1/sessions/refresh")
        self.assertEqual(json.loads(stub.requests[2]["body"]), {"refresh_token": "uzl_rt_1"})
        self.assertEqual(stub.requests[3]["headers"]["Authorization"], "Bearer uzl_at_2")

    def test_connection_failure(self):
        stub = Stub([])
        url = stub.url
        stub.close()
        client = Client(url, retries=1, sleep=lambda _: None, timeout=2)
        with self.assertRaises(ConnectionFailed):
            client.seasons()

    def test_204_returns_none_and_health(self):
        stub = self.stub((204, None, None), (200, {"status": "ok"}, None))
        client = Client(stub.url, key="k")
        self.assertIsNone(client.request("DELETE", "/news/1"))
        self.assertTrue(client.health())
        self.assertNotIn("Authorization", stub.requests[1]["headers"])


if __name__ == "__main__":
    unittest.main()
