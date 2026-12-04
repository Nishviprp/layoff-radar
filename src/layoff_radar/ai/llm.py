"""Tiny LLM client: Ollama (local, free) by default, or OpenAI / Anthropic with your own key.

LR_LLM_PROVIDER = auto | ollama | openai | anthropic | none
auto = Ollama if it is running, else OpenAI/Anthropic if a key is set, else none.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import requests

TIMEOUT = 120


@dataclass
class LLM:
    provider: str
    model: str

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"

    def complete(self, system: str, prompt: str, max_tokens: int = 400) -> str:
        if self.provider == "ollama":
            r = requests.post(
                f"{_ollama_url()}/api/chat",
                json={
                    "model": self.model,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                    "stream": False,
                    "think": False,
                    "options": {"temperature": 0.1, "num_predict": max_tokens},
                },
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            return r.json()["message"]["content"].strip()
        if self.provider == "openai":
            r = requests.post(
                f"{os.getenv('OPENAI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                json={
                    "model": self.model,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                    "temperature": 0.1,
                    "max_tokens": max_tokens,
                },
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        if self.provider == "anthropic":
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": os.environ["ANTHROPIC_API_KEY"],
                    "anthropic-version": "2023-06-01",
                },
                json={
                    "model": self.model,
                    "system": system,
                    "max_tokens": max_tokens,
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            return "".join(b.get("text", "") for b in r.json().get("content", [])).strip()
        raise RuntimeError(f"Unknown LLM provider {self.provider}")


def _ollama_url() -> str:
    return os.getenv("LR_OLLAMA_URL", "http://localhost:11434").rstrip("/")


def ollama_running() -> bool:
    try:
        return requests.get(f"{_ollama_url()}/api/tags", timeout=2).ok
    except requests.RequestException:
        return False


def get_llm() -> LLM | None:
    provider = os.getenv("LR_LLM_PROVIDER", "auto").strip().lower()
    ollama_model = os.getenv("LR_OLLAMA_MODEL", "llama3.2:3b")
    openai_model = os.getenv("LR_OPENAI_MODEL", "gpt-4.1-mini")
    anthropic_model = os.getenv("LR_ANTHROPIC_MODEL", "claude-haiku-5-5")
    if provider == "none":
        return None
    if provider == "ollama":
        return LLM("ollama", ollama_model)
    if provider == "openai":
        return LLM("openai", openai_model) if os.getenv("OPENAI_API_KEY") else None
    if provider == "anthropic":
        return LLM("anthropic", anthropic_model) if os.getenv("ANTHROPIC_API_KEY") else None
    if ollama_running():
        return LLM("ollama", ollama_model)
    if os.getenv("ANTHROPIC_API_KEY"):
        return LLM("anthropic", anthropic_model)
    if os.getenv("OPENAI_API_KEY"):
        return LLM("openai", openai_model)
    return None
