"""OpenAI-compatible Chat Completions client for Azure OpenAI (v1 or dated API),
OpenAI and OpenRouter, implemented over plain HTTPS (``requests``).

Features: function calling, structured outputs (JSON schema, with json_object
fallback), retries with back-off for 429/5xx, a circuit breaker, per-session token
budgets and a USD cost meter. Keys are read from settings and never logged.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field

import requests

log = logging.getLogger("cartpilot.llm")


class LLMError(Exception):
    pass


class BudgetExceeded(LLMError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    raw_arguments: str = ""


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    finish_reason: str = ""
    latency_ms: int = 0


class UsageMeter:
    """Thread-safe token and cost accounting (global + per session), persisted to the store."""

    def __init__(self, store, price_in: float, price_out: float):
        self.store = store
        self.price_in = price_in
        self.price_out = price_out
        self._lock = threading.Lock()

    def cost(self, tin: int, tout: int) -> float:
        return tin / 1e6 * self.price_in + tout / 1e6 * self.price_out

    def add(self, session_id: str | None, tin: int, tout: int) -> None:
        with self._lock:
            self.store.kv_incr("metric.llm_calls", 1)
            self.store.kv_incr("metric.tokens_in", tin)
            self.store.kv_incr("metric.tokens_out", tout)
            self.store.kv_incr("metric.llm_cost_usd", self.cost(tin, tout))
            if session_id:
                self.store.kv_incr(f"session_tokens:{session_id}", tin + tout)

    def session_tokens(self, session_id: str) -> int:
        return int(self.store.kv_get(f"session_tokens:{session_id}", 0) or 0)

    def totals(self) -> dict:
        g = self.store.kv_get
        return {"calls": int(g("metric.llm_calls", 0) or 0), "tokens_in": int(g("metric.tokens_in", 0) or 0),
                "tokens_out": int(g("metric.tokens_out", 0) or 0), "cost_usd": round(float(g("metric.llm_cost_usd", 0) or 0), 4)}


class LLMClient:
    RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}

    def __init__(self, settings, meter: UsageMeter):
        self.s = settings
        self.meter = meter
        self._failures = 0
        self._open_until = 0.0
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()
        self.http = requests.Session()

    # ------------------------------------------------------------ status
    @property
    def enabled(self) -> bool:
        return self.s.llm_enabled

    @property
    def available(self) -> bool:
        return self.enabled and time.time() >= self._open_until

    def _trip(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= 3:
                self._open_until = time.time() + 60
                log.warning("LLM circuit breaker open for 60s after repeated failures")

    def _ok(self) -> None:
        with self._lock:
            self._failures = 0

    # ------------------------------------------------------------ request
    def _entra_token(self) -> str:
        if self._token and self._token[1] - 120 > time.time():
            return self._token[0]
        try:
            from azure.identity import DefaultAzureCredential  # optional dependency
        except ImportError as exc:
            raise LLMError("AZURE_OPENAI_USE_ENTRA=true requires 'pip install azure-identity'") from exc
        tok = DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default")
        self._token = (tok.token, float(tok.expires_on))
        return tok.token

    def _endpoint(self) -> tuple[str, dict, dict]:
        s = self.s
        if s.llm_provider == "azure":
            base = s.azure_endpoint.rstrip("/")
            for suffix in ("/openai/v1", "/openai"):
                if base.endswith(suffix):
                    base = base[: -len(suffix)]
            headers = {"Content-Type": "application/json"}
            if s.azure_use_entra:
                headers["Authorization"] = f"Bearer {self._entra_token()}"
            else:
                headers["api-key"] = s.azure_api_key
            if s.azure_api_version.lower() in {"", "v1", "latest", "preview"}:
                return f"{base}/openai/v1/chat/completions", headers, {"model": s.azure_deployment}
            return (f"{base}/openai/deployments/{s.azure_deployment}/chat/completions?api-version={s.azure_api_version}",
                    headers, {})
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {s.openai_api_key}"}
        if s.llm_provider == "openrouter":
            headers.update({"HTTP-Referer": "https://github.com/cartpilot", "X-Title": "CartPilot capstone"})
        return f"{s.openai_base_url.rstrip('/')}/chat/completions", headers, {"model": s.model}

    def chat(self, messages: list[dict], tools: list[dict] | None = None, response_schema: dict | None = None,
             schema_name: str = "output", session_id: str | None = None, max_tokens: int | None = None) -> LLMResponse:
        if not self.available:
            raise LLMError("LLM unavailable (offline mode or circuit breaker open)")
        if session_id and self.meter.session_tokens(session_id) >= self.s.session_token_budget:
            raise BudgetExceeded(f"Session token budget of {self.s.session_token_budget} reached")
        url, headers, base_body = self._endpoint()
        body = dict(base_body, messages=messages, max_completion_tokens=max_tokens or self.s.max_completion_tokens)
        if self.s.reasoning_effort:
            body["reasoning_effort"] = self.s.reasoning_effort
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if response_schema:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": schema_name, "schema": response_schema, "strict": True}}
        downgraded = False
        last_err = ""
        for attempt in range(4):
            t0 = time.time()
            try:
                resp = self.http.post(url, headers=headers, json=body, timeout=self.s.llm_timeout_s)
            except requests.RequestException as exc:
                last_err = f"network error: {exc.__class__.__name__}"
                time.sleep(min(0.6 * (2 ** attempt), 6))
                continue
            latency = int((time.time() - t0) * 1000)
            if resp.status_code == 200:
                self._ok()
                return self._parse(resp.json(), latency, session_id)
            text = resp.text[:400]
            if resp.status_code == 400 and response_schema and not downgraded and "response_format" in text:
                body["response_format"] = {"type": "json_object"}
                body["messages"] = messages + [{"role": "system", "content":
                                                "Return only a JSON object matching this schema: " + json.dumps(response_schema)}]
                downgraded = True
                continue
            if resp.status_code in self.RETRY_STATUS and attempt < 3:
                retry_after = resp.headers.get("retry-after")
                try:
                    wait = min(float(retry_after), 8.0) if retry_after else 0.8 * (2 ** attempt)
                except ValueError:
                    wait = 0.8 * (2 ** attempt)
                last_err = f"HTTP {resp.status_code}"
                time.sleep(wait)
                continue
            self._trip()
            raise LLMError(f"LLM HTTP {resp.status_code}: {text}")
        self._trip()
        raise LLMError(f"LLM request failed after retries ({last_err})")

    def _parse(self, data: dict, latency: int, session_id: str | None) -> LLMResponse:
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                args = {"_invalid_json": raw[:500]}
            calls.append(ToolCall(id=tc.get("id") or f"call_{len(calls)}", name=fn.get("name", ""), arguments=args,
                                  raw_arguments=raw))
        usage = data.get("usage") or {}
        tin, tout = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        self.meter.add(session_id, tin, tout)
        return LLMResponse(content=msg.get("content"), tool_calls=calls, prompt_tokens=tin, completion_tokens=tout,
                           finish_reason=choice.get("finish_reason") or "", latency_ms=latency)

    def json(self, messages: list[dict], schema: dict, name: str, session_id: str | None = None,
             max_tokens: int = 900) -> tuple[dict, LLMResponse]:
        r = self.chat(messages, response_schema=schema, schema_name=name, session_id=session_id, max_tokens=max_tokens)
        text = (r.content or "").strip()
        if text.startswith("```"):
            text = text.strip("`").split("\n", 1)[-1]
        try:
            return json.loads(text), r
        except json.JSONDecodeError as exc:
            raise LLMError(f"Model returned invalid JSON for {name}") from exc
