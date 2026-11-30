"""Offline transport contract for the local OpenAI-compatible backends (ollama, omlx)."""

import io
import json
from unittest.mock import patch

import pytest

from entirecontext.core.llm import get_backend


class Response(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_request_and_registration(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "cloud-secret")
    monkeypatch.setenv("OMLX_API_KEY", "local-secret")
    seen = {}

    class Opener:
        def open(self, request, timeout):
            seen.update(
                url=request.full_url,
                timeout=timeout,
                headers=dict(request.header_items()),
                payload=json.loads(request.data),
            )
            return Response(b'{"choices":[{"message":{"content":"{}"},"finish_reason":"stop"}]}')

    with patch("entirecontext.core.llm.build_opener", return_value=Opener()) as build:
        assert get_backend("omlx", "local-model").complete("system", "five rows") == "{}"
    assert seen["url"] == "http://127.0.0.1:8000/v1/chat/completions"
    assert seen["timeout"] > 0
    assert seen["payload"]["model"] == "local-model"
    assert seen["payload"]["messages"] == [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "five rows"},
    ]
    assert seen["payload"]["stream"] is False
    assert 0 < seen["payload"]["max_tokens"] < 10000
    assert seen["headers"]["Authorization"] == "Bearer local-secret"
    assert "cloud-secret" not in str(seen)
    handlers = build.call_args.args
    assert handlers[0].proxies == {}
    assert handlers[1].redirect_request(None, None, None, None, None, None) is None


def _capture(seen):
    class Opener:
        def open(self, request, timeout):
            seen.update(url=request.full_url, payload=json.loads(request.data))
            return Response(b'{"choices":[{"message":{"content":"[]"},"finish_reason":"stop"}]}')

    return Opener()


def test_ollama_uses_openai_endpoint_with_same_guards(monkeypatch):
    monkeypatch.setenv("OMLX_BASE_URL", "http://127.0.0.1:9999/v1")  # must not leak into the ollama preset
    monkeypatch.setenv("OMLX_API_KEY", "omlx-secret")
    seen = {}
    with patch("entirecontext.core.llm.build_opener", return_value=_capture(seen)) as build:
        assert get_backend("ollama").complete("system", "user") == "[]"
    assert seen["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert seen["payload"]["model"] == "llama3"
    assert "enable_thinking" not in seen["payload"]
    assert "omlx-secret" not in str(seen)
    handlers = build.call_args.args
    assert handlers[0].proxies == {}
    assert handlers[1].redirect_request(None, None, None, None, None, None) is None


@pytest.mark.parametrize("name", ["ollama", "omlx"])
def test_plain_call_sends_no_response_format(name):
    """Callers without a schema (summaries, decision extraction) need plain text or a JSON array back."""
    seen = {}
    with patch("entirecontext.core.llm.build_opener", return_value=_capture(seen)):
        get_backend(name, "model").complete("s", "u")
    assert "response_format" not in seen["payload"]


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:8000/v1",
        "http://localhost:8000/v1",
        "http://127.0.0.2:8000/v1",
        "http://user@127.0.0.1:8000/v1",
        "http://127.0.0.1:8000/v1/other",
        "http://127.0.0.1/v1",
        "http://[::1]:8000/v1?x=1",
    ],
)
def test_rejects_non_exact_loopback_url(monkeypatch, url):
    monkeypatch.setenv("OMLX_BASE_URL", url)
    with pytest.raises(ValueError):
        get_backend("omlx", "model")


def test_requires_explicit_model():
    with pytest.raises(ValueError):
        get_backend("omlx")


def test_ipv6_loopback_and_no_key(monkeypatch):
    monkeypatch.setenv("OMLX_BASE_URL", "http://[::1]:9000/v1/")
    monkeypatch.delenv("OMLX_API_KEY", raising=False)
    seen = {}

    class Opener:
        def open(self, request, timeout):
            seen["url"] = request.full_url
            seen["headers"] = dict(request.header_items())
            return Response(b'{"choices":[{"message":{"content":"{}"},"finish_reason":"stop"}]}')

    with patch("entirecontext.core.llm.build_opener", return_value=Opener()):
        assert get_backend("omlx", "model").complete("s", "u") == "{}"
    assert seen["url"] == "http://[::1]:9000/v1/chat/completions"
    assert "Authorization" not in seen["headers"]


@pytest.mark.parametrize("name", ["ollama", "omlx"])
def test_http_failure_has_no_fallback(name):
    class Opener:
        def open(self, request, timeout):
            raise OSError("loopback unavailable")

    backend = get_backend(name, "model")
    with patch("entirecontext.core.llm.build_opener", return_value=Opener()) as build:
        with pytest.raises(OSError, match="loopback unavailable"):
            backend.complete("s", "u")
    assert build.call_count == 1


@pytest.mark.parametrize("name", ["ollama", "omlx"])
@pytest.mark.parametrize(
    "body",
    [
        b"bad",
        b"{}",
        b'{"choices":[{"message":{"content":null}}]}',
        b'{"choices":[{"message":{"content":"ok"},"finish_reason":"length"}]}',
        b"x" * (1024 * 1024 + 1),
    ],
)
def test_rejects_bad_response(name, body):
    class Opener:
        def open(self, request, timeout):
            return Response(body)

    backend = get_backend(name, "model")
    with patch("entirecontext.core.llm.build_opener", return_value=Opener()):
        with pytest.raises((ValueError, RuntimeError)):
            backend.complete("s", "u")


@pytest.mark.parametrize("name", ["ollama", "omlx"])
def test_batch_sets_schema_and_saves_results_by_slot(ec_repo, ec_db, monkeypatch, name):
    from entirecontext.core.auto_assess import enrich_assessment_batch, get_enrichment_candidates
    from tests.test_e2e_enrich_backlog import _rows

    _rows(ec_repo, ec_db, 2)
    candidates = get_enrichment_candidates(ec_db)
    requests = []

    class Opener:
        def open(self, request, timeout):
            payload = json.loads(request.data)
            requests.append(payload)
            slots = [row["slot"] for row in json.loads(payload["messages"][1]["content"])["inputs"]]
            response = json.dumps(
                {
                    "results": [
                        {
                            "slot": slot,
                            "verdict": "expand",
                            "impact_summary": slot,
                            "roadmap_alignment": "aligned",
                            "tidy_suggestion": "keep",
                        }
                        for slot in reversed(slots)
                    ]
                }
            )
            return Response(
                json.dumps({"choices": [{"message": {"content": response}, "finish_reason": "stop"}]}).encode()
            )

    monkeypatch.delenv("OMLX_BASE_URL", raising=False)
    config = {"futures": {"default_backend": name, "default_model": "test-model"}}
    with patch("entirecontext.core.llm.build_opener", return_value=Opener()):
        assert enrich_assessment_batch(ec_db, candidates, str(ec_repo), config, workspace_root=str(ec_repo)) == {
            candidate["id"] for candidate in candidates
        }
    assert len(requests) == 1
    fmt = requests[0]["response_format"]
    assert fmt["type"] == "json_schema"
    results = fmt["json_schema"]["schema"]["properties"]["results"]
    assert results["minItems"] == results["maxItems"] == 2
    assert results["items"]["properties"]["slot"]["enum"] == ["item-0", "item-1"]
    for i, candidate in enumerate(candidates):
        row = ec_db.execute("SELECT impact_summary FROM assessments WHERE id = ?", (candidate["id"],)).fetchone()
        assert row["impact_summary"] == f"item-{i}"
