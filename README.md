# uzl-api

Клиент открытого API United Zabas Launcher на Python 3.9+. Без внешних зависимостей.
Документация API - `https://uzl.kr1sal.com/docs`.

## Установка
```
pip install uzl-api
```
Пока пакет не опубликован в PyPI: `pip install git+https://github.com/kr1sal/uzl-api-python`.

## Использование
```python
from uzl_api import Client, ApiError

# По ключу API (его создает админ, права задает при создании)
client = Client("https://uzl.kr1sal.com", key="uzl_ak_...")
# От имени аккаунта: токены обновляются сами
# client = Client.login("https://uzl.kr1sal.com", "Ник", "пароль")

season = client.seasons()[0]
post = client.create_news(
    season=season["id"], title="Запуск сезона", body="Текст новости.",
    date="2026-12-28", published=True, idempotency_key="release-2026-12-28",
)
for item in client.news(season["id"]):   # страницы перебираются сами
    print(item["title"])
```

- Ошибки API - `ApiError` с `status`, `code`, `message` и наследники `Unauthorized`, `Forbidden`,
  `NotFound`, `Conflict`, `RateLimited`; сеть - `ConnectionFailed`. Общий родитель - `UzlError`.
- Повторы: `GET`, `PUT`, `DELETE` повторяются после сбоя связи и ответов 502-504; `POST` - только
  с `idempotency_key`; `429` ждет `Retry-After`. Число повторов - `retries`, пауза - `backoff`.
- Любой метод API без готовой функции: `client.request("GET", "/builds/vanilla/versions")` и
  `client.pages(...)` для списков.

## Пример и тесты
- `examples/publish_news.py` - опубликовать новость (из корня репозитория: `PYTHONPATH=src python examples/publish_news.py "Заголовок" "Текст"`).
- `PYTHONPATH=src python -m unittest discover -s tests` - тесты на локальном сервере-заглушке.

## Версии
`0.1.0` - первая. Библиотека следует версии API `v1`: поля ответов добавляются, не удаляются.

## Лицензия
MIT, см. `LICENSE`.
