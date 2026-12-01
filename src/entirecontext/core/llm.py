"""LLM backend abstraction for futures assessment."""

from __future__ import annotations

import json
import os
import subprocess
import re
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, urlopen


def strip_markdown_fences(content: str) -> str:
    """Strip markdown code fences from LLM response content."""
    if content.startswith("```"):
        content = content.split("\n", 1)[1] if "\n" in content else content
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()
    return content


class LLMBackend:
    """Base class for LLM backends."""

    def __init__(self, model: str | None = None):
        self.model = model

    def complete(self, system: str, user: str) -> str:
        raise NotImplementedError


class OpenAIBackend(LLMBackend):
    """OpenAI API backend. Requires OPENAI_API_KEY env var."""

    def __init__(self, model: str | None = None):
        super().__init__(model or "gpt-4o-mini")
        self.api_key = os.environ.get("OPENAI_API_KEY", "")

    def complete(self, system: str, user: str) -> str:
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY environment variable not set")
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.3,
            }
        ).encode()
        req = Request(
            "https://api.openai.com/v1/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        with urlopen(req) as resp:
            data = json.loads(resp.read())
        return data["choices"][0]["message"]["content"]


# Set in every CLI backend child process. EC's own hooks run inside that child
# (the Claude and Codex CLIs run repository hooks), and they skip capture when
# this variable is set, so an assessment or extraction call is never recorded
# as a session.
BACKEND_CALL_ENV = "EC_BACKEND_CALL"


def is_backend_call() -> bool:
    """True inside a ``CLIBackend`` child. Such a process owns no session and must attach nothing to one."""
    return bool(os.environ.get(BACKEND_CALL_ENV))


class CLIBackend(LLMBackend):
    """CLI subprocess backend for codex, claude, etc."""

    COMMANDS = {
        "codex": lambda prompt, model: ["codex", "exec", "-"],
        "claude": lambda prompt, model: ["claude", "-p", prompt, "--output-format", "json"],
    }

    def __init__(self, command: str = "codex", model: str | None = None):
        super().__init__(model)
        self.command = command
        self.cwd: str | None = None

    def complete(self, system: str, user: str) -> str:
        prompt = f"{system}\n\n---\n\n{user}"
        cmd_fn = self.COMMANDS.get(self.command)
        if cmd_fn is None:
            # Generic: just pass prompt as argument
            cmd = [self.command, prompt]
        else:
            cmd = cmd_fn(prompt, self.model)

        stdin_input = prompt if self.command == "codex" else None
        cwd_options = {"cwd": self.cwd} if self.cwd is not None else {}
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            input=stdin_input,
            env={**os.environ, BACKEND_CALL_ENV: "1"},
            **cwd_options,
        )
        if result.returncode != 0:
            raise RuntimeError(f"{self.command} failed (exit {result.returncode}): {result.stderr}")

        output = result.stdout.strip()
        # claude --output-format json wraps in JSON
        if self.command == "claude":
            try:
                data = json.loads(output)
                if isinstance(data, dict) and "result" in data:
                    return data["result"]
                if isinstance(data, list):
                    for item in reversed(data):
                        if isinstance(item, dict) and item.get("type") == "result" and "result" in item:
                            return item["result"]
            except json.JSONDecodeError:
                pass
        return output


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_LOOPBACK_V1 = re.compile(r"http://(?:127\.0\.0\.1|\[::1\]):([0-9]{1,5})/v1/?")


class LocalOpenAIBackend(LLMBackend):
    """OpenAI-compatible chat server on this machine (Ollama, oMLX), restricted to numeric loopback HTTP."""

    MAX_RESPONSE_BYTES = 1024 * 1024
    # Matches CLIBackend; enrichment leases assume each call finishes within this budget.
    TIMEOUT_SECONDS = 120

    def __init__(
        self,
        name: str,
        model: str | None = None,
        *,
        default_url: str,
        url_env: str | None = None,
        key_env: str | None = None,
        default_model: str | None = None,
        extra_payload: dict | None = None,
    ):
        model = model or default_model
        if not model or not model.strip():
            raise ValueError(f"{name} requires an explicit model ID")
        super().__init__(model)
        self.name = name
        self.base_url = os.environ.get(url_env, default_url) if url_env else default_url
        match = _LOOPBACK_V1.fullmatch(self.base_url)
        if not match:
            raise ValueError(f"{name} base URL must be numeric loopback HTTP with port and exact /v1 path")
        if not 1 <= int(match.group(1)) <= 65535:
            raise ValueError(f"{name} base URL port must be between 1 and 65535")
        self.api_key = os.environ.get(key_env) if key_env else None
        self.extra_payload = dict(extra_payload or {})

    def complete(self, system: str, user: str, *, schema: dict | None = None) -> str:
        body: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "max_tokens": 4096,
            "temperature": 0,
            **self.extra_payload,
        }
        # Only constrain output when the caller supplies a schema: other callers expect plain text or a JSON array.
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "futures_enrichment", "strict": True, "schema": schema},
            }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = Request(f"{self.base_url.rstrip('/')}/chat/completions", data=json.dumps(body).encode(), headers=headers)
        opener = build_opener(ProxyHandler({}), _NoRedirect())
        with opener.open(req, timeout=self.TIMEOUT_SECONDS) as resp:
            if resp.status != 200:
                raise RuntimeError(f"{self.name} returned HTTP {resp.status}")
            raw = resp.read(self.MAX_RESPONSE_BYTES + 1)
        if len(raw) > self.MAX_RESPONSE_BYTES:
            raise ValueError(f"{self.name} response exceeds byte limit")
        try:
            data = json.loads(raw)
            choice = data["choices"][0]
            content = choice["message"]["content"]
            if choice.get("finish_reason") != "stop":
                raise ValueError(f"{self.name} response did not finish normally")
            if not isinstance(content, str) or not content.strip():
                raise ValueError(f"{self.name} response content is missing or invalid")
            return content
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{self.name} response is invalid") from exc


class GitHubModelsBackend(LLMBackend):
    """GitHub Models backend. Uses GITHUB_TOKEN env var."""

    def __init__(self, model: str | None = None):
        super().__init__(model or "openai/gpt-4o-mini")
        self.api_key = os.environ.get("GITHUB_TOKEN", "")

    def complete(self, system: str, user: str) -> str:
        if not self.api_key:
            raise RuntimeError("GITHUB_TOKEN environment variable not set")
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.3,
            }
        ).encode()
        req = Request(
            "https://models.github.ai/inference/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        with urlopen(req) as resp:
            data = json.loads(resp.read())
        return data["choices"][0]["message"]["content"]


BACKENDS = {
    "openai": OpenAIBackend,
    "codex": lambda model=None: CLIBackend("codex", model),
    "claude": lambda model=None: CLIBackend("claude", model),
    # No URL override for Ollama: OLLAMA_HOST is a bind address and often not loopback.
    "ollama": lambda model=None: LocalOpenAIBackend(
        "ollama", model, default_url="http://127.0.0.1:11434/v1", default_model="llama3"
    ),
    "omlx": lambda model=None: LocalOpenAIBackend(
        "omlx",
        model,
        default_url="http://127.0.0.1:8000/v1",
        url_env="OMLX_BASE_URL",
        key_env="OMLX_API_KEY",
        extra_payload={"enable_thinking": False},
    ),
    "github": GitHubModelsBackend,
}


def get_backend(name: str = "openai", model: str | None = None) -> LLMBackend:
    """Get an LLM backend by name."""
    factory = BACKENDS.get(name)
    if factory is None:
        available = ", ".join(BACKENDS.keys())
        raise ValueError(f"Unknown backend '{name}'. Available: {available}")
    return factory(model=model)
