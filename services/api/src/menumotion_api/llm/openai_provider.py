"""Explicitly opted-in OpenAI Chat Completions adapter for the structured gateway.

Fixed HTTPS endpoint, no proxies or redirects, no tools, structured JSON output,
bounded timeout and output tokens. The key is read from a private file outside the
repository and is never logged; provider error bodies are discarded. Usage is
normalized into the gateway's mutually exclusive input categories.
"""

import json
import os
import stat
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from menumotion_api.llm.types import (
    ProviderFailure,
    ProviderRequest,
    ProviderResponse,
    Rates,
    Usage,
)

ENDPOINT = "https://api.openai.com/v1/chat/completions"
KEY_FILE = Path.home() / ".config/menumotion/openai.key"
MARKER = "\n<<<UNTRUSTED_CONTEXT_JSON>>>\n"
# Standard-tier list prices (micro-USD per 1M tokens), checked 2026-11-11 at
# https://developers.openai.com/api/docs/pricing. Reasoning tokens bill as output.
RATES = {
    "gpt-5.4-2026-03-05": Rates(
        input=2_500_000, output=15_000_000, cache_read=250_000, cache_creation=2_500_000
    ),
}
STOP = {
    "stop": "stop",
    "length": "max_tokens",
    "content_filter": "refusal",
    "tool_calls": "tool_use",
}

Transport = Callable[[dict[str, Any], dict[str, str], int], dict[str, Any]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def read_key(path: Path = KEY_FILE) -> str:
    info = path.stat()
    if info.st_mode & (stat.S_IRWXG | stat.S_IRWXO) or info.st_uid != os.getuid():
        raise PermissionError("The provider key file must be private to this user (chmod 600)")
    key = path.read_text().strip()
    if not key.startswith("sk-"):
        raise ValueError("The provider key file does not contain an API key")
    return key


def https_transport(body: dict[str, Any], headers: dict[str, str], timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(body).encode(), headers=headers, method="POST"
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return dict(json.load(response))
    except urllib.error.HTTPError as error:
        # Never keep provider bodies: they can echo prompt text.
        retryable = error.code in {408, 409, 429, 500, 502, 503, 504}
        raise ProviderFailure(
            sent=error.code >= 500 or error.code == 408, retryable=retryable
        ) from None
    except (urllib.error.URLError, TimeoutError):
        raise ProviderFailure(sent=True, retryable=True) from None


def split_prompt(prompt: str) -> tuple[str, str]:
    system, _, rest = prompt.partition(MARKER)
    if not rest:
        raise ValueError("Prompt is missing its untrusted context block")
    return system, MARKER.lstrip("\n") + rest


class OpenAIProvider:
    supports_images = True
    network = True  # requires GatewayConfig(allow_network=True)

    def __init__(self, transport: Transport = https_transport, key: str | None = None):
        self.transport = transport
        self._key = key

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.tools or request.tool_choice != "none":
            raise ValueError("Tools are disabled")
        if request.model not in RATES:
            raise ValueError("Unpriced provider model")
        system, context = split_prompt(request.prompt)
        body = {
            "model": request.model,
            "messages": [
                {"role": "developer", "content": system},
                {
                    "role": "user",
                    "content": context
                    if not request.images
                    else [
                        {"type": "text", "text": context},
                        *[
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": "data:image/png;base64," + image.data_base64,
                                    "detail": "high",
                                },
                            }
                            for image in request.images
                        ],
                    ],
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_output",
                    "schema": request.output_schema,
                    "strict": False,
                },
            },
            "reasoning_effort": request.effort,
            "max_completion_tokens": request.max_output_tokens,
            "store": False,
        }
        key = self._key or read_key()
        reply = self.transport(
            body,
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            request.timeout_seconds,
        )
        return normalize(reply, request)


def normalize(reply: dict[str, Any], request: ProviderRequest) -> ProviderResponse:
    usage_value = reply.get("usage") or {}
    prompt = usage_value.get("prompt_tokens")
    completion = usage_value.get("completion_tokens")
    cached = (usage_value.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
    if (
        type(prompt) is not int
        or type(completion) is not int
        or type(cached) is not int
        or not 0 <= cached <= prompt
    ):
        raise ProviderFailure(sent=True)  # unknown usage: reservation stays charged
    usage = Usage(
        input_tokens=prompt - cached, cache_read_input_tokens=cached, output_tokens=completion
    )
    if completion > request.max_output_tokens:
        return ProviderResponse(stop_reason="max_tokens", usage=usage)
    choice = (reply.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    if message.get("tool_calls"):
        return ProviderResponse(stop_reason="tool_use", usage=usage, tool_calls=("tool",))
    if message.get("refusal"):
        return ProviderResponse(stop_reason="refusal", usage=usage)
    stop = STOP.get(str(choice.get("finish_reason")), "refusal")
    content = message.get("content")
    return ProviderResponse(
        stop_reason=stop,  # type: ignore[arg-type]
        output=content if stop == "stop" and isinstance(content, str) else None,
        usage=usage,
    )
