"""Пример: опубликовать новость в текущем сезоне.

Ключ API создает админ (в лаунчере, раздел "Доступ к API", или POST /api-keys) с правом
news.write. Запуск из корня репозитория:

    UZL_URL=https://uzl.kr1sal.com UZL_KEY=uzl_ak_... PYTHONPATH=src python examples/publish_news.py "Заголовок" "Текст"
"""

import datetime
import hashlib
import os
import sys

from uzl_api import ApiError, Client


def main() -> int:
    if len(sys.argv) < 3:
        print('Использование: publish_news.py "Заголовок" "Текст" [номер сезона]')
        return 2
    title, body = sys.argv[1], sys.argv[2]
    client = Client(os.environ.get("UZL_URL", "https://uzl.kr1sal.com"), key=os.environ["UZL_KEY"])
    try:
        if len(sys.argv) > 3:
            season_id = int(sys.argv[3])
        else:
            season_id = next(s["id"] for s in client.seasons() if s.get("current"))
        today = datetime.date.today().isoformat()
        # Ключ идемпотентности из даты и заголовка: повторный запуск не создаст дубль.
        post = client.create_news(
            season=season_id, title=title, body=body, date=today, published=True,
            idempotency_key=f"example-{today}-{hashlib.sha256(title.encode()).hexdigest()[:16]}",
        )
    except ApiError as error:
        print(f"Сервер отказал: {error.status} {error.code}: {error.message}")
        return 1
    print(f"Новость опубликована: id {post['id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
