import json
import httpx
import pytest

from src.clients.errors import (
    ModelError,
    ModelInvalidOutputError,
    ModelMissingKeyError,
    ModelNetworkError,
    ModelProviderError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from src.clients.gemini import extract_search_filters


def test_missing_key_raises_model_missing_key_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ModelMissingKeyError, match="API key is not configured"):
        extract_search_filters("test prompt", api_key=None)


def test_key_sent_in_header_not_in_url():
    recorded_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded_requests.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": json.dumps({"room": "Room 101"})}]}}
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    secret_key = "secret-gemini-key-999"
    result = extract_search_filters(
        "find a room", api_key=secret_key, transport=transport
    )
    assert result == {"room": "Room 101"}
    assert len(recorded_requests) == 1
    req = recorded_requests[0]
    assert req.headers["x-goog-api-key"] == secret_key
    assert secret_key not in str(req.url)


def test_success_path():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["contents"][0]["parts"][0]["text"] == "laptop lab tomorrow"
        assert payload["generationConfig"]["response_mime_type"] == "application/json"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "room": "Room 101",
                                            "needs_equipment": True,
                                            "keywords": ["laptop", "lab"],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    res = extract_search_filters(
        "laptop lab tomorrow", api_key="test-key", transport=transport
    )
    assert res == {
        "room": "Room 101",
        "needs_equipment": True,
        "keywords": ["laptop", "lab"],
    }


def test_timeout_raises_model_timeout_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Request timed out after 10s")

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelTimeoutError, match="Model request timed out"):
        extract_search_filters("prompt", api_key="test-key", transport=transport)


def test_rate_limit_raises_model_rate_limit_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Resource exhausted"}})

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelRateLimitError, match="Model rate limit exceeded"):
        extract_search_filters("prompt", api_key="test-key", transport=transport)


def test_http_error_raises_model_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Service Unavailable")

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelProviderError, match="Model provider error"):
        extract_search_filters("prompt", api_key="test-key", transport=transport)


def test_network_error_raises_model_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Failed to establish connection")

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelNetworkError, match="Model network communication failed"):
        extract_search_filters("prompt", api_key="test-key", transport=transport)


def test_invalid_body_json_raises_model_invalid_output_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not a json response")

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelInvalidOutputError, match="Model returned invalid output"):
        extract_search_filters("prompt", api_key="test-key", transport=transport)


def test_missing_candidates_raises_model_invalid_output_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": []})

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelInvalidOutputError, match="Model returned invalid output"):
        extract_search_filters("prompt", api_key="test-key", transport=transport)


def test_candidate_text_not_valid_json_raises_model_invalid_output_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "not valid json text"}]}}]},
        )

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelInvalidOutputError, match="Model returned invalid output"):
        extract_search_filters("prompt", api_key="test-key", transport=transport)


def test_candidate_text_not_a_json_object_raises_model_invalid_output_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(["filter1", "filter2"])}]}}]},
        )

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelInvalidOutputError, match="Model output is not a JSON object"):
        extract_search_filters("prompt", api_key="test-key", transport=transport)


def test_exceptions_do_not_contain_key_url_or_prompt():
    secret_key = "secret-gemini-key-xyz-12345"
    secret_prompt = "user-confidential-search-query-67890"

    def fail_with_timeout(req):
        raise httpx.ReadTimeout("raw timeout message from httpx")

    def fail_with_connect(req):
        raise httpx.ConnectError("raw connection error from httpx")

    def fail_with_500(req):
        return httpx.Response(500, text="server crashed at https://generativelanguage.googleapis.com")

    for handler in [fail_with_timeout, fail_with_connect, fail_with_500]:
        transport = httpx.MockTransport(handler)
        with pytest.raises(ModelError) as exc_info:
            extract_search_filters(
                secret_prompt, api_key=secret_key, transport=transport
            )
        msg = str(exc_info.value)
        assert secret_key not in msg
        assert secret_prompt not in msg
        assert "http" not in msg.lower()
        assert "googleapis" not in msg.lower()
        assert "httpx" not in msg.lower()


def test_raised_error_suppresses_context_and_has_no_cause():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("raw timeout from httpx carrying https://generativelanguage.googleapis.com")

    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelTimeoutError) as exc_info:
        extract_search_filters("prompt", api_key="test-key", transport=transport)

    err = exc_info.value
    assert err.__cause__ is None
    assert err.__suppress_context__ is True
