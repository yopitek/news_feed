"""
T-288 §1.2: LocalVLLMSummarizer (GX10 vLLM) heads the chain only when
LOCAL_LLM_BASE_URL is set, so CI behaviour is unchanged.
"""
import threading
import time
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
import requests

from src.local_vllm_summarizer import LocalVLLMSummarizer
from src.models import NormalizedArticle
from src.summarizer import FallbackSummarizer, get_summarizer_chain, summarize_by_category

PROVIDER_KEYS = ["NVIDIA_API_KEY", "ZEABUR_API_KEY", "GOOGLE_API_KEY",
                 "SILICONFLOW_API_KEY", "DEEPSEEK_API_KEY"]
LOCAL_KEYS = ["LOCAL_LLM_BASE_URL", "LOCAL_LLM_MODEL", "LOCAL_LLM_API_KEY",
              "LOCAL_LLM_CONCURRENCY"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in PROVIDER_KEYS + LOCAL_KEYS:
        monkeypatch.delenv(k, raising=False)


class _Resp:
    def __init__(self, status_code, json_body=None, text=""):
        self.status_code = status_code
        self._json = json_body
        self.text = text

    def json(self):
        return self._json


def _ok(content="摘要"):
    return _Resp(200, {"choices": [{"message": {"content": content}}]})


def _article(i=0, lang="zh"):
    return NormalizedArticle(
        title=f"標題{i}", link=f"https://example.com/{i}",
        published=datetime(2026, 11, 29, tzinfo=timezone.utc), source_name="src",
        language=lang, tab="zh_news", rss_category="c", guid=str(i),
        description="這是一段夠長的文章描述，用來測試摘要退回的行為是否正確。" * 2,
    )


def test_chain_has_no_local_summarizer_without_base_url(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-x")
    assert not any(isinstance(s, LocalVLLMSummarizer) for s in get_summarizer_chain())


def test_chain_puts_local_first_when_base_url_set(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-x")
    chain = get_summarizer_chain()
    assert isinstance(chain[0], LocalVLLMSummarizer)
    assert type(chain[1]).__name__ == "DeepSeekSummarizer"


def test_local_alone_does_not_add_rss_fallback_head(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    chain = get_summarizer_chain()
    assert len(chain) == 1 and isinstance(chain[0], LocalVLLMSummarizer)
    assert not isinstance(chain[0], FallbackSummarizer)


def test_defaults_and_env_overrides(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8000/v1/")
    s = LocalVLLMSummarizer()
    assert s.api_base == "http://127.0.0.1:8000/v1/chat/completions"
    assert s.model == "qwen3.8-flash-next"
    assert s.concurrency == 3

    monkeypatch.setenv("LOCAL_LLM_MODEL", "other-model")
    monkeypatch.setenv("LOCAL_LLM_CONCURRENCY", "2")
    monkeypatch.setenv("LOCAL_LLM_API_KEY", "k-test")
    s = LocalVLLMSummarizer()
    assert s.model == "other-model"
    assert s.concurrency == 2
    assert s.headers["Authorization"] == "Bearer k-test"


def test_request_disables_thinking(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    sent = []

    def fake_post(url, **kw):
        sent.append((url, kw["json"], kw["timeout"]))
        return _ok()

    with patch.object(requests, "post", fake_post):
        assert LocalVLLMSummarizer()._call_api("sys", "user") == "摘要"
    url, payload, timeout = sent[0]
    assert url == "http://127.0.0.1:8000/v1/chat/completions"
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert payload["model"] == "qwen3.8-flash-next"
    assert timeout == 60


def test_error_rate_over_20_percent_disables(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    s = LocalVLLMSummarizer()
    # 7 ok + 3 empty-but-transient (5xx exhausted) = 30% after 10 calls.
    responses = [_ok()] * 7 + [_Resp(500, text="x")] * 9
    with patch.object(requests, "post", lambda *a, **k: responses.pop(0)):
        with patch("src.summarizer.time.sleep", lambda _s: None):
            for _ in range(10):
                s._call_api("sys", "user")
    assert s.disabled is True


def test_error_rate_needs_minimum_sample(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    s = LocalVLLMSummarizer()
    responses = [_Resp(500, text="x")] * 3 + [_ok()] * 3
    with patch.object(requests, "post", lambda *a, **k: responses.pop(0)):
        with patch("src.summarizer.time.sleep", lambda _s: None):
            s._call_api("sys", "user")   # one failed article (3 attempts)
            s._call_api("sys", "user")
            s._call_api("sys", "user")
    assert s.disabled is False


def test_low_error_rate_keeps_enabled(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    s = LocalVLLMSummarizer()
    responses = [_ok()] * 9 + [_Resp(500, text="x")] * 3 + [_ok()] * 10
    with patch.object(requests, "post", lambda *a, **k: responses.pop(0)):
        with patch("src.summarizer.time.sleep", lambda _s: None):
            for _ in range(20):
                s._call_api("sys", "user")
    assert s.disabled is False


class _SlowSummarizer:
    """Records how many summarize() calls overlap."""

    def __init__(self, concurrency):
        self.concurrency = concurrency
        self.disabled = False
        self.active = 0
        self.peak = 0
        self.lock = threading.Lock()

    def summarize(self, article):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(0.02)
        with self.lock:
            self.active -= 1
        return f"sum:{article.guid}"


def _articles(n):
    return {"zh_news": {"c": [_article(i) for i in range(n)]}}


def test_summarize_by_category_runs_up_to_concurrency_in_parallel():
    head = _SlowSummarizer(concurrency=3)
    with patch("src.summarizer.get_summarizer_chain", lambda: [head]):
        out = summarize_by_category(_articles(9))
    assert head.peak == 3
    # Order is preserved.
    assert [a.summary for a in out["zh_news"]["c"]] == [f"sum:{i}" for i in range(9)]


def test_summarize_by_category_is_sequential_without_concurrency_attr():
    head = _SlowSummarizer(concurrency=3)
    del head.concurrency
    with patch("src.summarizer.get_summarizer_chain", lambda: [head]):
        summarize_by_category(_articles(4))
    assert head.peak == 1


def test_disabled_local_head_falls_through_to_cloud():
    class _Cloud:
        disabled = False
        calls = 0

        def summarize(self, article):
            _Cloud.calls += 1
            return "cloud"

    head = _SlowSummarizer(concurrency=3)
    head.disabled = True
    with patch("src.summarizer.get_summarizer_chain", lambda: [head, _Cloud()]):
        out = summarize_by_category(_articles(5))
    assert [a.summary for a in out["zh_news"]["c"]] == ["cloud"] * 5
    assert head.peak == 0
