"""Client for the Gemini model provider.

Every failure raises a ModelError from src/clients/errors.py, the call has a
timeout, and the service then runs its keyword fallback.
"""

import json
import os
from typing import Any

import httpx

from src.clients.errors import (
    ModelError,
    ModelInvalidOutputError,
    ModelMissingKeyError,
    ModelNetworkError,
    ModelProviderError,
    ModelRateLimitError,
    ModelTimeoutError,
)

ENDPOINT_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def extract_search_filters(
    prompt: str,
    *,
    api_key: str | None = None,
    model_name: str | None = None,
    timeout_seconds: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    key = api_key or os.environ.get("GEMINI_API_KEY")
    if not key:
        raise ModelMissingKeyError("API key is not configured") from None

    model = model_name or os.environ.get("MODEL_NAME", "gemini-2.5-flash")
    url = ENDPOINT_TEMPLATE.format(model=model)
    headers = {
        "x-goog-api-key": key,
        "Content-Type": "application/json",
    }
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "response_mime_type": "application/json"
        },
    }

    try:
        with httpx.Client(timeout=timeout_seconds, transport=transport) as client:
            response = client.post(url, headers=headers, json=payload)
    except httpx.TimeoutException:
        raise ModelTimeoutError("Model request timed out") from None
    except httpx.RequestError:
        raise ModelNetworkError("Model network communication failed") from None
    except Exception:
        raise ModelProviderError("Model provider error") from None

    if response.status_code == 429:
        raise ModelRateLimitError("Model rate limit exceeded") from None
    if response.status_code != 200:
        raise ModelProviderError("Model provider error") from None

    try:
        body = response.json()
        candidates = body["candidates"]
        content_parts = candidates[0]["content"]["parts"]
        text_output = content_parts[0]["text"]
    except Exception:
        raise ModelInvalidOutputError("Model returned invalid output") from None

    try:
        parsed = json.loads(text_output)
    except Exception:
        raise ModelInvalidOutputError("Model returned invalid output") from None

    if not isinstance(parsed, dict):
        raise ModelInvalidOutputError("Model output is not a JSON object") from None

    return parsed
