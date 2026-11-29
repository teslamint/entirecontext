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
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, input=stdin_input, **cwd_options)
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


class OllamaBackend(LLMBackend):
    """Ollama local model backend."""

    def __init__(self, model: str | None = None, base_url: str = "http://localhost:11434"):
        super().__init__(model or "llama3")
        self.base_url = base_url

    def complete(self, system: str, user: str) -> str:
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "stream": False,
            }
        ).encode()
        req = Request(
            f"{self.base_url}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req) as resp:
            data = json.loads(resp.read())
        return data["message"]["content"]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OMLXBackend(LLMBackend):
    """Opt-in OpenAI-compatible backend restricted to numeric loopback HTTP."""

    MAX_RESPONSE_BYTES = 1024 * 1024

    def __init__(self, model: str | None = None):
        if not model or not model.strip():
            raise ValueError("omlx requires an explicit model ID")
        super().__init__(model)
        self.base_url = os.environ.get("OMLX_BASE_URL", "http://127.0.0.1:8000/v1")
        if not re.fullmatch(r"http://(?:127\.0\.0\.1|\[::1\]):[0-9]{1,5}/v1/?", self.base_url):
            raise ValueError("OMLX_BASE_URL must be numeric loopback HTTP with port and exact /v1 path")
        port = int(self.base_url.split(":")[-1].split("/")[0])
        if not 1 <= port <= 65535:
            raise ValueError("OMLX_BASE_URL port must be between 1 and 65535")
        self.api_key = os.environ.get("OMLX_API_KEY")

    def complete(self, system: str, user: str, *, schema: dict | None = None) -> str:
        response_format = (
            {"type": "json_object"}
            if schema is None
            else {
                "type": "json_schema",
                "json_schema": {"name": "futures_enrichment", "strict": True, "schema": schema},
            }
        )
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "stream": False,
                "max_tokens": 4096,
                "response_format": response_format,
                "temperature": 0,
                "enable_thinking": False,
            }
        ).encode()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = Request(f"{self.base_url.rstrip('/')}/chat/completions", data=payload, headers=headers)
        opener = build_opener(ProxyHandler({}), _NoRedirect())
        with opener.open(req, timeout=30) as resp:
            if resp.status != 200:
                raise RuntimeError(f"omlx returned HTTP {resp.status}")
            raw = resp.read(self.MAX_RESPONSE_BYTES + 1)
        if len(raw) > self.MAX_RESPONSE_BYTES:
            raise ValueError("omlx response exceeds byte limit")
        try:
            data = json.loads(raw)
            choice = data["choices"][0]
            content = choice["message"]["content"]
            if choice.get("finish_reason") != "stop":
                raise ValueError("omlx response did not finish normally")
            if not isinstance(content, str) or not content.strip():
                raise ValueError("omlx response content is missing or invalid")
            return content
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("omlx response is invalid") from exc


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
    "ollama": OllamaBackend,
    "omlx": OMLXBackend,
    "github": GitHubModelsBackend,
}


def get_backend(name: str = "openai", model: str | None = None) -> LLMBackend:
    """Get an LLM backend by name."""
    factory = BACKENDS.get(name)
    if factory is None:
        available = ", ".join(BACKENDS.keys())
        raise ValueError(f"Unknown backend '{name}'. Available: {available}")
    return factory(model=model)
