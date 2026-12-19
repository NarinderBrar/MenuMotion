"""Use an already-installed loopback Ollama model; never pull, proxy or use cloud aliases."""

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ENDPOINT = "http://127.0.0.1:11434"
MAX_BYTES = 2 * 1024 * 1024


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key in local response")
        result[key] = value
    return result


def invalid_constant(value: str) -> Any:
    raise ValueError("Nonfinite JSON value in local response")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        raise RuntimeError("Local model redirects are disabled")


def local_request(
    path: str, body: dict[str, Any] | None = None, timeout: int = 5
) -> dict[str, Any]:
    if path not in {"/api/tags", "/api/show", "/api/chat"}:
        raise ValueError("Unsupported local model operation")
    request = Request(
        ENDPOINT + path,
        data=json.dumps(body, allow_nan=False).encode() if body else None,
        headers={"Content-Type": "application/json"},
        method="POST" if body else "GET",
    )
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Local response exceeds limit")
    result = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    if not isinstance(result, dict):
        raise ValueError("Invalid local model response")
    return result


@dataclass(frozen=True)
class LocalModel:
    name: str
    digest: str
    context_tokens: int = 16384

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+(?::[a-zA-Z0-9_.-]+)?", self.name) or (
            self.name.lower().endswith(":cloud")
        ):
            raise ValueError("Only an installed local model name is allowed")
        if not re.fullmatch(r"[0-9a-f]{64}", self.digest):
            raise ValueError("An exact installed model digest is required")
        if self.context_tokens not in {8192, 16384}:
            raise ValueError("Unsupported bounded local context size")

    @classmethod
    def installed(cls, name: str) -> "LocalModel":
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+(?::[a-zA-Z0-9_.-]+)?", name) or name.lower().endswith(
            ":cloud"
        ):
            raise ValueError("Only an installed local model name is allowed")
        model = next(
            (item for item in local_request("/api/tags")["models"] if item["name"] == name), None
        )
        if (
            not model
            or model.get("remote_model")
            or model.get("remote_host")
            or model.get("size", 0) < 1024 * 1024
            or model.get("details", {}).get("format") != "gguf"
        ):
            raise ValueError("Model must already exist locally as a GGUF model")
        details = local_request("/api/show", {"model": name})
        if details.get("remote_model") or details.get("remote_host"):
            raise ValueError("Cloud-backed models are not allowed")
        return cls(name, model["digest"])

    def chat(
        self,
        system: str,
        context: str,
        schema: dict[str, Any],
        *,
        seed: int = 42,
        max_output_tokens: int = 2048,
        timeout: int = 120,
        images: list[str] | None = None,
    ) -> dict[str, Any]:
        current = self.installed(self.name)
        if current.digest != self.digest:
            raise ValueError("The pinned installed local model changed")
        if not 1 <= max_output_tokens <= 4096 or not 1 <= timeout <= 120:
            raise ValueError("Local call exceeds output or time bounds")
        if len((system + context + json.dumps(schema)).encode()) > 40000:
            raise ValueError("Local prompt is too large")
        message: dict[str, Any] = {"role": "user", "content": context}
        if images:
            if len(images) > 4 or sum(len(image) for image in images) > 8 * 1024 * 1024:
                raise ValueError("Too many selected image bytes")
            message["images"] = images
        result = local_request(
            "/api/chat",
            {
                "model": self.name,
                "messages": [{"role": "system", "content": system}, message],
                "stream": False,
                "think": False,
                "format": schema,
                "keep_alive": "5m",
                "options": {
                    "temperature": 0,
                    "seed": seed,
                    "num_ctx": self.context_tokens,
                    "num_predict": max_output_tokens,
                },
            },
            timeout,
        )
        if (
            not result.get("done")
            or result.get("done_reason") != "stop"
            or result.get("message", {}).get("tool_calls")
            or result.get("model") != self.name
            or not isinstance(result.get("message", {}).get("content"), str)
        ):
            raise ValueError("Local model response was incomplete or attempted tools")
        for field in ("prompt_eval_count", "eval_count", "total_duration"):
            if type(result.get(field)) is not int or result[field] < 0:
                raise ValueError("Invalid local usage accounting")
        return result
