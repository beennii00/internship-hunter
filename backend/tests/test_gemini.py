import json

import httpx
import pytest
from pydantic import BaseModel

from app.config import get_settings
from app.services import llm


class Out(BaseModel):
    name: str


def _resp(status, payload):
    return httpx.Response(status, json=payload, request=httpx.Request("POST", "https://x"))


def _ok(text):
    return _resp(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})


@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()
    slept = []
    monkeypatch.setattr(llm.time, "sleep", slept.append)
    yield slept
    get_settings.cache_clear()


def test_rate_limit_is_waited_out_then_parsed(gemini, monkeypatch):
    replies = [_resp(429, {"error": {"details": [{"retryDelay": "17s"}]}}), _ok('```json\n{"name": "Acme"}\n```')]
    sent = []
    monkeypatch.setattr(llm.httpx, "post", lambda url, json, timeout, headers: sent.append((url, json)) or replies.pop(0))
    assert llm.structured(Out, "sys", "doc", "task").name == "Acme"
    assert 17.0 in gemini and "gemini-3.8-flash" in sent[0][0]
    assert "<untrusted_document>" in sent[0][1]["contents"][0]["parts"][0]["text"]


def test_daily_cap_stops_cleanly(gemini, monkeypatch):
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: _resp(429, {"error": {"message": "GenerateRequestsPerDayPerProjectPerModel"}}))
    with pytest.raises(llm.LLMUnavailable, match="diario"):
        llm.structured(Out, "sys", "doc", "task")
