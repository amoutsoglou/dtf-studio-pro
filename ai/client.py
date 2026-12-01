"""
client.py - Σύνδεση με LLM.

Providers:
  ollama  : http://localhost:11434   (/api/chat, NDJSON streaming)
  9router : http://localhost:20128/v1 (OpenAI-compatible)
  openai  : οποιοδήποτε OpenAI-compatible endpoint (/chat/completions, SSE)
"""
import json
import os
import base64
import urllib.request
import urllib.error
from dataclasses import dataclass, asdict, fields
from typing import Callable, Iterator, List, Optional

from jobflow.storage import app_dir

PROVIDERS = {
    "ollama": "http://localhost:11434",
    "9router": "http://localhost:20128/v1",
    "openai": "https://api.openai.com/v1",
}


@dataclass
class AIConfig:
    provider: str = "ollama"
    base_url: str = PROVIDERS["ollama"]
    model: str = "llama3.2"
    api_key: str = ""
    temperature: float = 0.3
    timeout: int = 120
    enabled: bool = True

    @classmethod
    def load(cls) -> "AIConfig":
        p = os.path.join(app_dir(), "ai.json")
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            names = {x.name for x in fields(cls)}
            return cls(**{k: v for k, v in d.items() if k in names})
        except Exception:
            return cls()

    def save(self):
        p = os.path.join(app_dir(), "ai.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2, ensure_ascii=False)


class AIError(Exception):
    pass


def _req(url, body: Optional[dict], cfg: AIConfig, method=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(url, data=data, method=method or ("POST" if data else "GET"))
    r.add_header("Content-Type", "application/json")
    if cfg.api_key:
        r.add_header("Authorization", f"Bearer {cfg.api_key}")
    try:
        return urllib.request.urlopen(r, timeout=cfg.timeout)
    except urllib.error.HTTPError as e:
        try:
            msg = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            msg = ""
        raise AIError(f"HTTP {e.code}: {msg}")
    except urllib.error.URLError as e:
        raise AIError(f"Δεν υπάρχει σύνδεση με {cfg.base_url} ({e.reason}). "
                      f"Τρέχει ο server ({cfg.provider});")
    except TimeoutError:
        raise AIError("Λήξη χρόνου αναμονής")


def _is_ollama(cfg):
    return cfg.provider == "ollama"


def list_models(cfg: AIConfig) -> List[str]:
    base = cfg.base_url.rstrip("/")
    if _is_ollama(cfg):
        with _req(base + "/api/tags", None, cfg) as r:
            d = json.load(r)
        return sorted(m["name"] for m in d.get("models", []))
    with _req(base + "/models", None, cfg) as r:
        d = json.load(r)
    return sorted(m.get("id", "") for m in d.get("data", []) if m.get("id"))


def _messages(msgs: List[dict], image_png: Optional[bytes], ollama: bool) -> List[dict]:
    out = [dict(m) for m in msgs]
    if image_png and out:
        b64 = base64.b64encode(image_png).decode()
        last = out[-1]
        if ollama:
            last["images"] = [b64]
        else:
            last["content"] = [{"type": "text", "text": last["content"]},
                               {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}}]
    return out


def chat_stream(cfg: AIConfig, msgs: List[dict], image_png: Optional[bytes] = None,
                json_mode: bool = False, stop: Optional[Callable[[], bool]] = None) -> Iterator[str]:
    """Παράγει κομμάτια κειμένου καθώς έρχονται."""
    base = cfg.base_url.rstrip("/")
    if _is_ollama(cfg):
        body = {"model": cfg.model, "messages": _messages(msgs, image_png, True), "stream": True,
                "options": {"temperature": cfg.temperature}}
        if json_mode:
            body["format"] = "json"
        with _req(base + "/api/chat", body, cfg) as r:
            for line in r:
                if stop and stop():
                    return
                line = line.strip()
                if not line:
                    continue
                d = json.loads(line)
                if "error" in d:
                    raise AIError(d["error"])
                piece = d.get("message", {}).get("content", "")
                if piece:
                    yield piece
                if d.get("done"):
                    return
    else:
        body = {"model": cfg.model, "messages": _messages(msgs, image_png, False), "stream": True,
                "temperature": cfg.temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        with _req(base + "/chat/completions", body, cfg) as r:
            for raw in r:
                if stop and stop():
                    return
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    d = json.loads(data)
                except json.JSONDecodeError:
                    continue
                ch = (d.get("choices") or [{}])[0]
                piece = (ch.get("delta") or {}).get("content") or ""
                if piece:
                    yield piece


def chat(cfg: AIConfig, msgs: List[dict], image_png: Optional[bytes] = None, json_mode=False) -> str:
    return "".join(chat_stream(cfg, msgs, image_png, json_mode))


def extract_json(text: str) -> dict:
    """Βρίσκει το πρώτο έγκυρο JSON object μέσα στο κείμενο (και σε ```json blocks)."""
    t = text.strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    depth, start = 0, -1
    for i, ch in enumerate(t):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    return json.loads(t[start:i + 1])
                except Exception:
                    start = -1
    raise AIError("Η απάντηση δεν περιέχει έγκυρο JSON")
