"""Описания ответов API для подсказок редактора. Во время работы ответы - обычные словари:
новые поля в ответе (внутри `v1` их добавляют) не ломают программу."""

from __future__ import annotations

from typing import List, Optional, TypedDict


class Account(TypedDict):
    id: int
    name: str
    role: str
    created_at: str


class Post(TypedDict):
    id: int
    season: int
    title: str
    body: str
    image: Optional[dict]
    date: str
    published: bool


class Season(TypedDict):
    id: int
    name: str
    description: str
    current: bool
    position: int


class Build(TypedDict):
    slug: str
    name: str


class ApiKey(TypedDict):
    id: int
    name: str
    prefix: str
    permissions: List[str]
    created_at: str
    expires_at: Optional[str]
    last_used_at: Optional[str]
    revoked_at: Optional[str]


class CreatedApiKey(ApiKey):
    key: str
