"""Thin, direct Ollama HTTP adapter (no SDK, no agent, no tools).

Endpoint policy: literal IP only (no hostnames -> no DNS rebinding), http scheme, explicit port,
no credentials/path/query. Loopback is allowed by default; RFC1918 private or Tailscale
(100.64.0.0/10) addresses only when passed explicitly by the owner. Ambient environment
variables (OLLAMA_HOST, HTTP(S)_PROXY, ...) are ignored; proxies are disabled and redirects refused.
The endpoint is re-validated before every request.

Model policy: the exact tag must be listed by /api/tags with a 64-hex digest, must not be
remote/cloud-backed (remote_host/remote_model fields, ':cloud'/'-cloud' tags), is never pulled,
and its digest is pinned for the run and re-checked before each packet.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import time
import urllib.error
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
MAX_META_BYTES = 4_000_000


class PolicyError(RuntimeError):
    """Refused before any manuscript text is sent (fail closed)."""


class TransportError(RuntimeError):
    """Transient transport failure (retryable once)."""


class ModelError(RuntimeError):
    """Non-retryable model/server error."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise PolicyError(f"HTTP redirect refused ({code})")


def validate_endpoint(url: str, allow_lan: bool = False) -> str:
    if "://" not in url:
        url = "http://" + url
    u = urlsplit(url)
    if u.scheme != "http":
        raise PolicyError("Endpoint must use http:// to a local/LAN literal IP")
    if u.username or u.password or u.query or u.fragment or u.path not in ("", "/"):
        raise PolicyError("Endpoint must not contain credentials, path, query or fragment")
    try:
        ip = ipaddress.ip_address(u.hostname or "")
    except ValueError:
        raise PolicyError("Endpoint host must be a literal IP address (no hostnames)") from None
    if u.port is None:
        raise PolicyError("Endpoint must include an explicit port")
    if ip.is_loopback:
        pass
    elif allow_lan and ((ip.is_private and not ip.is_link_local and not ip.is_multicast) or (ip.version == 4 and ip in TAILSCALE)):
        pass
    else:
        raise PolicyError("Endpoint is not loopback" + ("" if allow_lan else " (LAN/Tailscale requires explicit --allow-lan)"))
    host = f"[{ip}]" if ip.version == 6 else str(ip)
    return f"http://{host}:{u.port}"


@dataclass
class ChatResult:
    raw: str
    prompt_tokens: int | None
    eval_tokens: int | None
    duration_s: float
    done_reason: str | None
    thinking_chars: int
    simulated: bool = False
    thinking: str | None = None


class OllamaAdapter:
    name = "ollama"
    simulated = False

    def __init__(self, endpoint: str, model: str, cfg: dict, allow_lan: bool = False):
        self.allow_lan = allow_lan
        self.endpoint = validate_endpoint(endpoint, allow_lan)
        self.model = model
        self.ec = cfg["editorial"]
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())
        self.pinned_digest: str | None = None
        self.server_version: str | None = None

    # -- HTTP --------------------------------------------------------------------------------
    def _request(self, path: str, body: dict | None, timeout: float, cap: int) -> dict:
        base = validate_endpoint(self.endpoint, self.allow_lan)  # re-validate before every request
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = Request(base + path, data=data, method="GET" if body is None else "POST",
                      headers={"Content-Type": "application/json", "Accept": "application/json"})
        try:
            with self._opener.open(req, timeout=timeout) as r:
                raw = r.read(cap + 1)
        except PolicyError:
            raise
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                raise PolicyError(f"HTTP redirect refused ({exc.code})") from None
            detail = exc.read(2000).decode("utf-8", "replace")
            if exc.code >= 500:
                raise TransportError(f"server error {exc.code}") from None
            raise ModelError(f"HTTP {exc.code}: {detail[:300]}") from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            raise TransportError(f"{type(exc).__name__}: {getattr(exc, 'reason', exc)}") from None
        if len(raw) > cap:
            raise ModelError("response exceeds byte cap")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            raise ModelError("server returned non-JSON payload") from None

    # -- Preflight ---------------------------------------------------------------------------
    def inventory_entry(self) -> dict:
        tags = self._request("/api/tags", None, 10, MAX_META_BYTES)
        for m in tags.get("models", []):
            if m.get("name") == self.model or m.get("model") == self.model:
                return m
        raise PolicyError(f"Model {self.model!r} is not installed locally (no automatic pull)")

    def preflight(self) -> dict:
        if re.search(r"(:|-)cloud\b", self.model):
            raise PolicyError("Cloud model aliases are refused")
        self.server_version = self._request("/api/version", None, 10, 10_000).get("version")
        m = self.inventory_entry()
        digest = m.get("digest", "")
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise PolicyError("Model has no verifiable local digest")
        if m.get("remote_host") or m.get("remote_model"):
            raise PolicyError("Model is remote/cloud-backed; refused")
        show = self._request("/api/show", {"model": self.model}, 20, MAX_META_BYTES)
        if show.get("remote_host") or show.get("remote_model"):
            raise PolicyError("Model definition is remote/cloud-backed; refused")
        details = m.get("details") or show.get("details") or {}
        if not details.get("format"):
            raise PolicyError("Model has no local weight format; refused")
        caps = show.get("capabilities") or m.get("capabilities") or []
        if "completion" not in caps:
            raise PolicyError("Model does not advertise completion capability")
        ctx = next((v for k, v in (show.get("model_info") or {}).items() if k.endswith(".context_length")), None)
        self.pinned_digest = digest
        return {"model": self.model, "digest": digest, "server_version": self.server_version,
                "endpoint": self.endpoint, "family": details.get("family"), "parameter_size": details.get("parameter_size"),
                "quantization": details.get("quantization_level"), "format": details.get("format"),
                "model_max_context": ctx, "capabilities": caps}

    def current_digest(self) -> str:
        return self.inventory_entry().get("digest", "")

    def served_context(self) -> int | None:
        try:
            ps = self._request("/api/ps", None, 10, MAX_META_BYTES)
        except Exception:
            return None
        for m in ps.get("models", []):
            if m.get("name") == self.model or m.get("model") == self.model:
                return m.get("context_length")
        return None

    # -- Inference ---------------------------------------------------------------------------
    def chat(self, messages: list[dict], schema: dict) -> ChatResult:
        ec = self.ec
        body = {"model": self.model, "messages": messages, "stream": False, "format": schema,
                "options": {"temperature": ec["temperature"], "seed": ec["seed"], "num_ctx": ec["num_ctx"],
                            "num_predict": ec["max_output_tokens"]},
                "keep_alive": "10m"}
        if "gpt-oss" in self.model:
            body["think"] = "low"
        elif "qwen3" in self.model:
            body["think"] = False
        assert "tools" not in body  # no tool definitions are ever sent
        t0 = time.monotonic()
        r = self._request("/api/chat", body, ec["request_timeout_s"], ec["max_response_bytes"] * 4)
        dt = time.monotonic() - t0
        msg = r.get("message") or {}
        if msg.get("tool_calls"):
            raise ModelError("model attempted a tool call; refused")
        return ChatResult(raw=msg.get("content", ""), prompt_tokens=r.get("prompt_eval_count"),
                          eval_tokens=r.get("eval_count"), duration_s=round(dt, 3), done_reason=r.get("done_reason"),
                          thinking_chars=len(msg.get("thinking") or ""), thinking=msg.get("thinking"))
