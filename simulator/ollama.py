"""Local-only decision adapter. The model can return one index, never an action."""

from http.client import HTTPConnection, HTTPException
import json
import os

from .definitions import unique_fields


MODELS = ("qwen3.5:4b", "qwen3:1.7b")


def payload(view, choices, model):
    context = {key: view[key] for key in ("mission", "location", "energy")}
    context["visits"] = {person: m.get("checks", 0) + 1 for person, m in view["memory"].items()}
    context["choices"] = [a["type"] + " " + a.get("target", a.get("title", "")) for a in choices]
    return {
        "model": model, "stream": False, "think": False,
        "options": {"num_ctx": 2048, "num_predict": 32, "temperature": 0.3},
        "messages": [
            {"role": "system", "content": "Choose the next useful action. Return its zero-based index as choice."},
            {"role": "user", "content": json.dumps(context, separators=(",", ":"))},
        ],
        "format": {"type": "object", "properties": {"choice": {
            "type": "integer", "enum": list(range(len(choices)))}},
            "required": ["choice"], "additionalProperties": False},
    }


def query(host, timeout, data=None):
    conn = HTTPConnection(host, 11434, timeout=min(timeout, 1))
    try:
        conn.connect()
        conn.sock.settimeout(timeout)
        if data is None:
            conn.request("GET", "/api/tags")
        else:
            conn.request("POST", "/api/chat", json.dumps(data), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status == 404:
            return None
        if response.status != 200:
            raise HTTPException("Ollama unavailable")
        limit = 262144 if data is None else 16384
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("oversized response")
        return json.loads(raw, object_pairs_hook=unique_fields)
    finally:
        conn.close()


def select(view, choices, *, desktop=False, timeout=20):
    host = "host.docker.internal" if desktop else "127.0.0.1"
    override = os.getenv("OWS_MODEL", "auto")
    if override == "off":
        return None, "disabled"
    try:
        tags = query(host, min(timeout, 2))
        installed = {m["name"] for m in tags["models"] if not m.get("remote_host")} if tags else set()
        model = next((m for m in MODELS if m in installed and override in ("auto", m)), None)
        if not model:
            return None, "model missing"
        result = query(host, timeout, payload(view, choices, model))
        if result is None:
            return None, "model missing"
        content = result["message"]["content"]
        if result.get("done") is not True or result.get("model", model) != model or not isinstance(content, str):
            return None, "invalid reply"
        reply = json.loads(content, object_pairs_hook=unique_fields)
        if isinstance(reply, dict) and reply.keys() == {"choice"}:
            index = reply["choice"]
            if type(index) is int and 0 <= index < len(choices):
                return index, model
    except TimeoutError:
        return None, "timed out"
    except (HTTPException, OSError):
        return None, "unavailable"
    except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
        pass
    return None, "invalid reply"
