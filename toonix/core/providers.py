"""External translation providers with the user's own API keys (BYOK).

Only TRANSLATION uses them. Calls are made here, by the Python backend; keys live in the OS secret
store (core/secrets.py) and never reach the browser, the projects (.wcu) or the logs.

Adding a provider later = one ProviderSpec in PROVIDERS. Its `kind` picks the wire adapter:
  openai     any OpenAI-compatible /chat/completions API (OpenAI, DeepSeek, OpenRouter, local servers)
  anthropic  Anthropic Messages API
  gemini     Google Gemini generateContent
  gcloud     Google Cloud Translation v2 (machine translation, no LLM)

LLM providers get the lines as JSON with ids (so every translation maps back to its balloon), the
glossary terms that occur in them, and the previous lines of the chapter as context. Big pages are
sent in chunks; a chunk cut by the output limit is split and retried; ids missing in the answer are
asked again once. Usage (tokens / characters, and cost only when the provider reports it or the user
entered prices) is written to data/translate-usage.jsonl.
"""
from __future__ import annotations

import base64
import json
import logging
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .secrets import SecretStore, SecretStoreError, mask

log = logging.getLogger("toonix.providers")
USER_AGENT = "Toonix/0.1 (local webtoon editor)"
TIMEOUT = 120
CHUNK_ITEMS, CHUNK_CHARS = 30, 3500
CONTEXT_LINES, CONTEXT_CHARS = 12, 1800


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    kind: str                      # openai | anthropic | gemini | gcloud
    default_base: str
    custom_base: bool = False      # the user may point it at another URL
    list_models: bool = True       # the API can list models
    fixed_models: tuple = ()       # documented parameter values when it cannot list
    unit: str = "tokens"           # what the provider bills: tokens | characters
    key_url: str = ""
    note: str = ""


PROVIDERS: dict[str, ProviderSpec] = {}


def register_provider(spec: ProviderSpec) -> None:
    PROVIDERS[spec.id] = spec


for _spec in (
    ProviderSpec("openai", "OpenAI", "openai", "https://api.openai.com/v1", custom_base=True,
                 key_url="https://platform.openai.com/api-keys",
                 note="Custom URL: any OpenAI-compatible server (e.g. a local LM Studio / Ollama endpoint)."),
    ProviderSpec("anthropic", "Anthropic Claude", "anthropic", "https://api.anthropic.com",
                 key_url="https://console.anthropic.com/settings/keys"),
    ProviderSpec("gemini", "Google Gemini", "gemini", "https://generativelanguage.googleapis.com",
                 key_url="https://aistudio.google.com/apikey"),
    ProviderSpec("deepseek", "DeepSeek", "openai", "https://api.deepseek.com", custom_base=True,
                 key_url="https://platform.deepseek.com/api_keys"),
    ProviderSpec("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1",
                 key_url="https://openrouter.ai/keys",
                 note="Reports the cost of every request and the price of every model."),
    ProviderSpec("nvidia", "NVIDIA (build.nvidia.com)", "openai", "https://integrate.api.nvidia.com/v1",
                 key_url="https://build.nvidia.com (profile → API keys, key starts with nvapi-)",
                 note="Free tier with request limits. The model list also shows retired models: if one answers "
                      "“no longer available”, pick another."),
    ProviderSpec("gcloud", "Google Cloud Translation", "gcloud", "https://translation.googleapis.com",
                 list_models=False, fixed_models=("nmt", "base"), unit="characters",
                 key_url="https://console.cloud.google.com/apis/credentials",
                 note="Machine translation (not an LLM): glossary terms are substituted; no page context."),
):
    register_provider(_spec)


# ---- errors ---------------------------------------------------------------------------------------
# Models that cannot translate text (moderation, embeddings, rerankers, speech, detection...). Hidden from the list.


# ---- content policy (adult manga/webtoons): refusals are reported, never hidden, never worked around ---------------
# HTTP errors that mean "the provider's content policy refused this" (not a broken request).
CONTENT_POLICY_ERROR = re.compile(r"content[_ ]policy|content_filter|content management policy|safety system|"
                                  r"responsible ai polic|prohibited[_ ]content|violat\w* (?:our|the) (?:usage )?polic", re.I)
# Gemini finishReason values that are a safety/policy stop.
GEMINI_BLOCKS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}
# A model answering a refusal sentence instead of the JSON (checked only when no line came back).
REFUSAL_TEXT = re.compile(r"\bI(?:'m| am) (?:not able|unable) to\b|\bI can(?:no|')t (?:help|assist|translate|comply|provide|"
                          r"do that)|\bI won'?t (?:translate|help|provide)|\bagainst (?:my|our|the) (?:guidelines|"
                          r"policies|content policy)|\bnão posso (?:ajudar|traduzir)|\bno puedo (?:ayudar|traducir)", re.I)


class ProviderError(Exception):
    """code: provider_not_configured | auth_failed | quota_exceeded | rate_limited | model_not_found |
    provider_unavailable | provider_unreachable | provider_bad_response | invalid_request"""
    STATUS = {"provider_not_configured": 409, "auth_failed": 401, "quota_exceeded": 402, "rate_limited": 429,
              "model_not_found": 404, "model_unavailable_for_account": 404, "invalid_request": 400,
              "content_blocked": 422}

    def __init__(self, code: str, message: str, provider: str = "", retry_after: float | None = None,
                 status: int | None = None):
        super().__init__(message)
        self.code, self.message, self.provider, self.retry_after = code, message, provider, retry_after
        self.status = status             # upstream HTTP status (401 vs 403); None for network errors
        self.state = ""                  # named connection state, set by ProviderManager.test
        self.attempts: list[dict] = []   # Smart AI Router: [{provider, code}] of every provider tried

    @property
    def http_status(self) -> int:
        return self.STATUS.get(self.code, 502)


def _scrub(text: str, secrets: tuple[str, ...]) -> str:
    for secret in secrets:
        if secret and len(secret) >= 6:
            text = text.replace(secret, "***")
    return re.sub(r"(key=)[^&\s\"']+", r"\1***", text)


def _message(payload, raw: str) -> str:
    if isinstance(payload, dict):
        if not payload.get("error") and (payload.get("detail") or payload.get("title")):     # RFC 7807 (NVIDIA)
            return str(payload.get("detail") or payload.get("title"))
        err = payload.get("error", payload)
        if isinstance(err, dict):
            msg = err.get("message") or err.get("msg")
            if isinstance(err.get("error"), dict):
                msg = msg or err["error"].get("message")
            if msg:
                return str(msg)
        if isinstance(err, str):
            return err
    return raw[:300]


def classify(status: int, payload, raw: str, provider: str, retry_after: float | None = None) -> ProviderError:
    msg = _message(payload, raw)
    low = (msg + " " + raw[:500]).lower()
    if status in (401, 403) or "api key not valid" in low or "api_key_invalid" in low or "invalid api key" in low \
            or "incorrect api key" in low or "authentication" in low and status == 400:
        return ProviderError("auth_failed", f"{provider}: the API key was refused ({msg}).", provider, status=status)
    if status == 402 or "insufficient_quota" in low or "credit balance" in low or "insufficient balance" in low \
            or "billing" in low or "exceeded your current quota" in low:
        return ProviderError("quota_exceeded", f"{provider}: no balance / quota left on this key ({msg}).", provider)
    if status == 429:
        return ProviderError("rate_limited", f"{provider}: request limit reached, try again shortly ({msg}).",
                             provider, retry_after)
    if CONTENT_POLICY_ERROR.search(low):           # refused by the provider's content policy, not a broken request
        return ProviderError("content_blocked", f"{provider}: blocked by the provider's content policy ({msg}).",
                             provider, status=status)
    if status == 404 and ("function id" in low or "in account is not found" in low or "not found for account" in low):
        return ProviderError("model_unavailable_for_account",
                             f"{provider}: this model is not enabled for this account/key. The account may lack "
                             f"\"Public API Endpoints\" access (build.nvidia.com) or the model was retired. "
                             f"Choose another model ({msg}).", provider, status=status)
    if status in (404, 410) or "end of life" in low or "no longer available" in low \
            or "model" in low and ("not found" in low or "does not exist" in low or "not supported" in low):
        return ProviderError("model_not_found", f"{provider}: model not available for this key ({msg}).", provider)
    if status in (500, 502, 503, 504, 529) or "overloaded" in low:
        return ProviderError("provider_unavailable", f"{provider}: service unavailable ({status}: {msg}).",
                             provider, retry_after)
    return ProviderError("invalid_request", f"{provider}: request refused ({status}: {msg}).", provider)


def _http(method: str, url: str, headers: dict, body: dict | None, timeout: float = TIMEOUT):
    """-> (status, payload, raw_text, headers). Network failures raise ProviderError. Tests replace this."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"User-Agent": USER_AGENT, "Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status, resp_headers = resp.status, dict(resp.headers)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        status, resp_headers = exc.code, dict(exc.headers or {})
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError("provider_unreachable", f"Could not reach {urllib.parse.urlsplit(url).netloc}: "
                            f"{getattr(exc, 'reason', exc)}") from None
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = None
    return status, payload, raw, resp_headers


# ---- wire adapters --------------------------------------------------------------------------------
@dataclass
class ChatResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float | None = None
    truncated: bool = False


class Call:
    """One configured provider: spec + base URL + model + key."""

    def __init__(self, spec: ProviderSpec, key: str, model: str, base: str, cancel: threading.Event | None = None):
        self.spec, self.key, self.model, self.cancel = spec, key, model, cancel
        self.base = (base or spec.default_base).rstrip("/")
        self.custom = bool(base) and base.rstrip("/") != spec.default_base

    # -- transport with retries on rate limit / overload --
    def request(self, method: str, path: str, headers: dict, body: dict | None = None, retries: int = 2):
        url = self.base + path
        for attempt in range(retries + 1):
            status, payload, raw, resp_headers = _http(method, url, headers, body)
            if 200 <= status < 300:
                return payload if payload is not None else {}
            try:
                retry_after = float(resp_headers.get("Retry-After") or resp_headers.get("retry-after") or 0) or None
            except ValueError:
                retry_after = None
            error = classify(status, payload, _scrub(raw, (self.key,)), self.spec.label, retry_after)
            error.message = _scrub(error.message, (self.key,))
            if error.code not in ("rate_limited", "provider_unavailable") or attempt == retries:
                raise error
            wait = min(30.0, retry_after or 2.0 * 2 ** attempt)
            log.info("%s: %s, retrying in %.0fs", self.spec.label, error.code, wait)
            if self.cancel is not None and self.cancel.wait(wait):
                raise error
            if self.cancel is None:
                time.sleep(wait)
        raise ProviderError("provider_unavailable", f"{self.spec.label}: no answer.")

    def _blocked(self, reason) -> "ProviderError":
        """The provider refused the content (its own safety/policy signal). Never retried on the same model."""
        return ProviderError("content_blocked", f"{self.spec.label} · {self.model or '?'}: the provider's content policy "
                             f"did not allow this text ({str(reason)[:120]}). Try another model or provider.", self.spec.label)

    # -- chat (LLM) --
    def chat(self, system: str, user: str, max_tokens: int, images: list[bytes] | None = None) -> ChatResult:
        """`images` (PNG bytes, e.g. OCR crops) go with the user message in each provider's own format."""
        kind = self.spec.kind
        b64 = [base64.b64encode(img).decode("ascii") for img in images or []]
        if kind == "openai":
            content = user if not b64 else [{"type": "text", "text": user}] + [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}} for data in b64]
            body = {"model": self.model, "messages": [{"role": "system", "content": system},
                                                      {"role": "user", "content": content}]}
            if self.spec.id == "openai" and not self.custom:
                body["max_completion_tokens"] = max_tokens          # reasoning models reject max_tokens/temperature
            else:
                body["max_tokens"], body["temperature"] = max_tokens, 0.3
            if self.spec.id in ("openai", "deepseek") and not self.custom:
                body["response_format"] = {"type": "json_object"}
            if self.spec.id == "nvidia":
                # Nemotron reasoning models spend most of the budget on hidden reasoning (about 300 tokens for three
                # lines) and sometimes end with an empty message. Translation needs no reasoning: off = faster, cheaper.
                body["chat_template_kwargs"] = {"enable_thinking": False}
            headers = {"Authorization": f"Bearer {self.key}"}
            if self.spec.id == "openrouter":
                body["usage"] = {"include": True}                  # the answer then carries its real cost
                headers["X-Title"] = "Toonix"
            data = self.request("POST", "/chat/completions", headers, body)
            try:
                choice = data["choices"][0]
                text = choice["message"].get("content") or ""
            except (KeyError, IndexError, TypeError):
                raise ProviderError("provider_bad_response", f"{self.spec.label}: unexpected answer.") from None
            if choice.get("finish_reason") == "content_filter" or choice["message"].get("refusal"):
                raise self._blocked(choice["message"].get("refusal") or "content_filter")
            usage = data.get("usage") or {}
            cost = usage.get("cost")
            return ChatResult(text, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0),
                              float(cost) if isinstance(cost, (int, float)) else None, choice.get("finish_reason") == "length")
        if kind == "anthropic":
            content = user if not b64 else [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}} for data in b64
            ] + [{"type": "text", "text": user}]
            body = {"model": self.model, "max_tokens": max_tokens, "temperature": 0.3, "system": system,
                    "messages": [{"role": "user", "content": content}]}
            data = self.request("POST", "/v1/messages", {"x-api-key": self.key, "anthropic-version": "2023-06-01"}, body)
            if data.get("stop_reason") == "refusal":
                raise self._blocked("refusal")
            text = "".join(part.get("text", "") for part in data.get("content") or [] if part.get("type") == "text")
            usage = data.get("usage") or {}
            return ChatResult(text, int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0),
                              None, data.get("stop_reason") == "max_tokens")
        if kind == "gemini":
            body = {"systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": "image/png", "data": data}}
                                                            for data in b64] + [{"text": user}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3,
                                         "maxOutputTokens": max_tokens + 4096}}     # room for "thinking" models
            model = urllib.parse.quote(self.model.removeprefix("models/"), safe="-._")
            data = self.request("POST", f"/v1beta/models/{model}:generateContent", {"x-goog-api-key": self.key}, body)
            candidates = data.get("candidates") or []
            block = (data.get("promptFeedback") or {}).get("blockReason")
            if block:                                   # the INPUT was blocked by Google's safety system
                raise self._blocked(block)
            if not candidates:
                raise ProviderError("provider_bad_response", f"{self.spec.label}: the request was not answered (no answer).")
            cand = candidates[0]
            if cand.get("finishReason") in GEMINI_BLOCKS:
                raise self._blocked(cand["finishReason"])
            text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or [] if not p.get("thought"))
            usage = data.get("usageMetadata") or {}
            out = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
            return ChatResult(text, int(usage.get("promptTokenCount") or 0), out, None, cand.get("finishReason") == "MAX_TOKENS")
        raise ProviderError("invalid_request", f"{self.spec.label} is not a chat model provider.")

    # -- models --
    def models(self) -> list[dict]:
        kind = self.spec.kind
        if not self.spec.list_models:
            return [{"id": m, "label": m} for m in self.spec.fixed_models]
        if kind == "openai":
            data = self.request("GET", "/models", {"Authorization": f"Bearer {self.key}"}, retries=1)
            out = []
            for m in data.get("data") or []:
                entry = {"id": m.get("id"), "label": m.get("name") or m.get("id")}
                arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
                # capability data when the provider sends it (OpenRouter): what goes in/out, JSON output, context
                if isinstance(arch.get("output_modalities"), list):
                    entry["output"] = [str(x) for x in arch["output_modalities"]]
                    entry["input"] = [str(x) for x in arch.get("input_modalities") or []]
                if isinstance(m.get("supported_parameters"), list):
                    entry["structured"] = bool({"structured_outputs", "response_format"} & set(m["supported_parameters"]))
                if isinstance(m.get("context_length"), int):
                    entry["context"] = m["context_length"]
                price = m.get("pricing") or {}
                try:
                    if "prompt" in price and "completion" in price:   # OpenRouter: USD per token (strings)
                        entry["price_in"] = round(float(price["prompt"]) * 1e6, 6)
                        entry["price_out"] = round(float(price["completion"]) * 1e6, 6)
                except (TypeError, ValueError):
                    pass
                if entry["id"]:
                    out.append(entry)
            return sorted(out, key=lambda e: e["id"])
        if kind == "anthropic":
            data = self.request("GET", "/v1/models?limit=1000", {"x-api-key": self.key, "anthropic-version": "2023-06-01"}, retries=1)
            # Anthropic's API serves only text-out chat models (documented); images are an input option.
            return [{"id": m["id"], "label": m.get("display_name") or m["id"], "output": ["text"], "input": ["text", "image"]}
                    for m in data.get("data") or [] if m.get("id")]
        if kind == "gemini":
            data = self.request("GET", "/v1beta/models?pageSize=1000", {"x-goog-api-key": self.key}, retries=1)
            return [{"id": m["name"].removeprefix("models/"), "label": m.get("displayName") or m["name"],
                     "methods": list(m.get("supportedGenerationMethods") or []),
                     **({"context": m["inputTokenLimit"]} if isinstance(m.get("inputTokenLimit"), int) else {})}
                    for m in data.get("models") or [] if m.get("name")]
        return []

    # -- Google Cloud Translation v2 --
    def gcloud_languages(self) -> dict:
        return self.request("GET", "/language/translate/v2/languages?target=en", {"x-goog-api-key": self.key}, retries=1)

    def gcloud_translate(self, texts: list[str], source: str, target: str) -> tuple[list[str], str | None]:
        body = {"q": texts, "target": _gcloud_code(target), "format": "text"}
        if source != "auto":
            body["source"] = _gcloud_code(source)
        if self.model:
            body["model"] = self.model
        data = self.request("POST", "/language/translate/v2", {"x-goog-api-key": self.key}, body)
        try:
            items = data["data"]["translations"]
        except (KeyError, TypeError):
            raise ProviderError("provider_bad_response", f"{self.spec.label}: unexpected answer.") from None
        if len(items) != len(texts):
            raise ProviderError("provider_bad_response", f"{self.spec.label}: {len(items)} answers for {len(texts)} lines.")
        detected = next((i.get("detectedSourceLanguage") for i in items if i.get("detectedSourceLanguage")), None)
        return [i.get("translatedText", "") for i in items], detected


def _gcloud_code(lang: str) -> str:
    return {"pt-BR": "pt", "pt-PT": "pt-PT"}.get(lang, lang)


# ---- usage history -----------------------------------------------------------------------------------
class UsageLog:
    MAX_BYTES = 2 * 1024 * 1024

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def add(self, entry: dict) -> None:
        entry = {"ts": time.time(), **entry}
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            if self.path.stat().st_size > self.MAX_BYTES:
                lines = self.path.read_text(encoding="utf-8").splitlines()[-4000:]
                self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def entries(self) -> list[dict]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def summary(self, limit: int = 50) -> dict:
        entries = self.entries()
        totals: dict[str, dict] = {}
        for e in entries:
            key = f"{e.get('provider')}|{e.get('model') or ''}"
            t = totals.setdefault(key, {"provider": e.get("provider"), "model": e.get("model"), "requests": 0,
                                        "input_tokens": 0, "output_tokens": 0, "characters": 0, "lines": 0,
                                        "cost": 0.0, "priced": 0, "unpriced": 0, "errors": 0})
            t["requests"] += int(e.get("requests") or 0)
            for k in ("input_tokens", "output_tokens", "characters", "lines"):
                t[k] += int(e.get(k) or 0)
            if e.get("cost") is not None:
                t["cost"] += float(e["cost"])
                t["priced"] += 1
            elif e.get("requests"):
                t["unpriced"] += 1                 # a paid request without a known price
            t["errors"] += 0 if e.get("ok", True) else 1
        for t in totals.values():
            # a total is shown only when every billed request had a known cost
            t["cost"] = round(t["cost"], 6) if t.pop("priced") and not t.pop("unpriced") else None
            t.pop("unpriced", None)
        return {"totals": list(totals.values()), "recent": entries[-limit:][::-1], "count": len(entries)}

    def clear(self) -> None:
        with self._lock:
            self.path.unlink(missing_ok=True)


# ---- manager --------------------------------------------------------------------------------------------
def _parse_lines(text: str) -> dict[str, str]:
    """LLM answer -> {id: translation}. Accepts {"translations": [...]}, a bare list, or {id: text}."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)      # reasoning models (NVIDIA, DeepSeek R1…)
    text = text.split("</think>")[-1]                                      # reasoning without the opening tag
    # Read every JSON value in the answer, not just "first { to last }": some models (NVIDIA nemotron) repeat the
    # whole JSON twice, and a cut-off answer still holds complete lines. The first value for an id wins.
    decoder, out, pos = json.JSONDecoder(), {}, 0
    while (m := re.compile(r"[\[{]").search(text, pos)):
        try:
            data, pos = decoder.raw_decode(text, m.start())
        except ValueError:
            pos = m.start() + 1
            continue
        for k, v in _lines_of(data).items():
            out.setdefault(k, v)
    return out


def _lines_of(data) -> dict[str, str]:
    if isinstance(data, dict) and isinstance(data.get("translations"), list):
        data = data["translations"]
    elif isinstance(data, dict) and isinstance(data.get("items"), list):      # OCR assist answers
        data = data["items"]
    if isinstance(data, dict) and "id" in data and isinstance(data.get("text"), str):
        data = [data]                                                      # one line of a cut-off list
    if isinstance(data, list):
        return {str(item["id"]): item["text"] for item in data
                if isinstance(item, dict) and "id" in item and isinstance(item.get("text"), str)}
    if isinstance(data, dict):
        return {str(k): v for k, v in data.items() if isinstance(v, str)}
    return {}


def _chunks(items: list[tuple[int, str]], max_items: int, max_chars: int) -> list[list[tuple[int, str]]]:
    out, cur, size = [], [], 0
    for item in items:
        if cur and (len(cur) >= max_items or size + len(item[1]) > max_chars):
            out.append(cur)
            cur, size = [], 0
        cur.append(item)
        size += len(item[1])
    if cur:
        out.append(cur)
    return out


def _system_prompt(source: str, target: str) -> str:
    from .translator import LANGUAGE_NAMES
    src = "the original language (detect it)" if source == "auto" else LANGUAGE_NAMES.get(source, source)
    tgt = LANGUAGE_NAMES.get(target, target)
    return (f"You are a professional manga/webtoon translator. Translate each speech balloon from {src} into {tgt}.\n"
            "- Natural, fluent dialogue that keeps the tone, emotion and meaning; short like comic lettering.\n"
            "- Keep character names, places and recurring terms consistent with previous_context.\n"
            "- Use the glossary translations exactly.\n"
            "- approved_examples (when present) are lines a human approved earlier in this series: reuse their names, "
            "terms and tone; do not copy them for lines that say something else.\n"
            "- Keep line breaks where the original has them. Do not merge, split, skip, explain or add lines.\n"
            "- Sound effects and interjections: translate or adapt them; keep URLs unchanged.\n"
            'Answer ONLY with JSON: {"translations": [{"id": "<id>", "text": "<translation>"}]} '
            "with exactly one entry for every input id.")


def _only_this_model(message: str, provider: str) -> str:
    """model_unavailable_for_account when other models of the provider already answered with this key: then the key
    and the account's API access work, and the cause is this one model (not served to the account, or retired)."""
    detail = re.search(r"Choose another model \((.*)\)\.$", message, re.S)
    return (f"{provider}: this model is not served to this account (other models of this provider answered with this "
            f"key, so the key and the account's API access work). Choose another model"
            f"{f' ({detail.group(1)})' if detail else ''}.")


# Providers whose model list answers without checking the key (NVIDIA: GET /v1/models gives 200 with a wrong key or none,
# measured 2026-11-30): listing models proves nothing about the key there, only a translation does.
PUBLIC_MODEL_LIST = frozenset({"nvidia"})


def _test_state(exc: ProviderError) -> str:
    if exc.code == "provider_not_configured":
        return "not_configured"
    if exc.code == "auth_failed":
        return "unauthorized" if exc.status == 403 else "invalid_key"
    if exc.code in ("model_not_found", "model_unavailable_for_account"):
        return "model_unavailable"
    named = {"rate_limited": "rate_limited", "provider_unreachable": "unreachable", "quota_exceeded": "no_quota",
             "empty_response": "model_incompatible", "provider_bad_response": "model_incompatible",
             "provider_unavailable": "temporary_failure"}
    return named.get(exc.code, "error")


NO_CANDIDATE = ("Smart AI Router: nenhum provedor ligado tem chave e modelo salvos. Abra Configurações → "
                "Provedores de IA (Gerenciador de IA), cole a chave, escolha o modelo, clique em Salvar e deixe o "
                "provedor ligado.")


KEY_NOT_ON_THIS_PC = ("a chave salva antes não está neste computador (reinstalar o Windows apaga as chaves guardadas): "
                      "cole a chave de novo e clique em Salvar")


def _missing(spec: "ProviderSpec", cfg: dict, has_secret: bool = True) -> str | None:
    """Why the router skips this provider (PT-BR), or None when it is usable. `has_secret`: the key itself is in the
    secret store (the mask in translate-providers.json survives a Windows reinstall or a backup; the key does not)."""
    if not cfg.get("key_mask"):
        return "sem chave"
    if not has_secret:
        return KEY_NOT_ON_THIS_PC
    if cfg.get("enabled", True) is False:
        return "desligado no Gerenciador de IA"
    if not cfg.get("model") and spec.kind != "gcloud":
        return "chave salva, mas nenhum modelo salvo (escolha o modelo e clique em Salvar)"
    return None


class ProviderManager:
    def __init__(self, data_dir: Path, secrets: SecretStore | None = None):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "translate-providers.json"
        self.secrets = secrets or SecretStore(self.data_dir)
        self.usage = UsageLog(self.data_dir / "translate-usage.jsonl")
        self._lock = threading.Lock()
        self._unavailable: dict[tuple[str, str], tuple[str, str]] = {}   # (provider, model) -> (code, message); session only
        self._sticky: dict[str, str] = {}      # batch tag -> provider that worked (Smart AI Router); session only

    # -- configuration (no secrets in this file) --
    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data.setdefault("providers", {})
        data.setdefault("default", None)
        return data

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    @staticmethod
    def _spec(pid: str) -> ProviderSpec:
        spec = PROVIDERS.get(pid)
        if spec is None:
            raise ProviderError("invalid_request", f"Unknown translation provider: {pid}")
        return spec

    @staticmethod
    def _secret_name(pid: str) -> str:
        return f"translate/{pid}"

    def _has_secret(self, pid: str, cfg: dict) -> bool:
        """True when the key itself is in the secret store. A `key_mask` in translate-providers.json alone proves
        nothing: reinstalling Windows erases the Credential Manager entry, and a restored backup brings the mask back
        without the key. Nothing is changed here (the mask is kept: pasting the key again restores everything)."""
        if not cfg.get("key_mask"):
            return False
        try:
            return bool(self.secrets.get(self._secret_name(pid)))
        except SecretStoreError:
            return True                      # store unreadable right now: do not claim the key is gone

    def public(self) -> dict:
        data = self._load()
        out = []
        for spec in PROVIDERS.values():
            cfg = data["providers"].get(spec.id, {})
            present = self._has_secret(spec.id, cfg)
            out.append({"id": spec.id, "label": spec.label, "kind": spec.kind, "default_base": spec.default_base,
                        "custom_base": spec.custom_base, "list_models": spec.list_models,
                        "fixed_models": list(spec.fixed_models), "unit": spec.unit, "key_url": spec.key_url, "note": spec.note,
                        "model": cfg.get("model") or "", "base_url": cfg.get("base_url") or "",
                        "price_in": cfg.get("price_in"), "price_out": cfg.get("price_out"),
                        "has_key": present, "key_mask": cfg.get("key_mask"),
                        "key_missing": bool(cfg.get("key_mask")) and not present,
                        "enabled": cfg.get("enabled", True) is not False,
                        "default": data["default"] == spec.id})
        return {"providers": out, "default": data["default"], "secret_backend": self.secrets.backend}

    def update(self, pid: str, body: dict) -> dict:
        spec = self._spec(pid)
        with self._lock:
            data = self._load()
            cfg = data["providers"].setdefault(pid, {})
            key = body.get("api_key")
            if (isinstance(key, str) and key.strip()) or "model" in body:
                self._clear_unavailable(pid)
            if isinstance(key, str) and key.strip():
                key = key.strip()
                if len(key) < 8 or any(c.isspace() for c in key):
                    raise ProviderError("invalid_request", "That does not look like an API key.")
                self.secrets.set(self._secret_name(pid), key)
                cfg["key_mask"] = mask(key)
            if "model" in body:
                cfg["model"] = str(body.get("model") or "").strip()[:200]
            if "base_url" in body and spec.custom_base:
                url = str(body.get("base_url") or "").strip().rstrip("/")
                if url and not re.match(r"^https?://[^\s/]+", url):
                    raise ProviderError("invalid_request", "The URL must start with http:// or https://")
                cfg["base_url"] = url
            for name in ("price_in", "price_out"):
                if name in body:
                    value = body.get(name)
                    if value in (None, ""):
                        cfg.pop(name, None)
                    else:
                        try:
                            value = float(value)
                        except (TypeError, ValueError):
                            raise ProviderError("invalid_request", "Prices must be numbers.") from None
                        if value < 0 or not math.isfinite(value):
                            raise ProviderError("invalid_request", "Prices must be zero or more.")
                        cfg[name] = value
            if body.get("default") or (data["default"] is None and cfg.get("key_mask")):
                data["default"] = pid
            self._save(data)
        return self.public()

    def remove_key(self, pid: str) -> dict:
        self._spec(pid)
        with self._lock:
            self.secrets.delete(self._secret_name(pid))
            self._clear_unavailable(pid)
            data = self._load()
            data["providers"].get(pid, {}).pop("key_mask", None)
            if data["default"] == pid:
                data["default"] = next((p for p, c in data["providers"].items() if c.get("key_mask")), None)
            self._save(data)
        return self.public()

    def set_default(self, pid: str | None) -> dict:
        if pid:
            self._spec(pid)
        with self._lock:
            data = self._load()
            data["default"] = pid or None
            self._save(data)
        return self.public()

    def _clear_unavailable(self, pid: str) -> None:
        for mark in [m for m in list(self._unavailable) if m[0] == pid]:
            self._unavailable.pop(mark, None)

    def _call(self, pid: str, *, api_key: str | None = None, model: str | None = None, base_url: str | None = None,
              cancel=None, need_model: bool = True) -> Call:
        spec = self._spec(pid)
        cfg = self._load()["providers"].get(pid, {})
        key = (api_key or "").strip() or self.secrets.get(self._secret_name(pid))
        if not key and cfg.get("key_mask"):          # mask kept, key gone (Windows reinstalled / backup restored)
            raise ProviderError("provider_not_configured", f"{spec.label}: the key saved earlier is not on this computer "
                                "(reinstalling Windows erases saved keys). Paste it again in Settings → AI providers and "
                                "press Save.", spec.label)
        if not key:
            raise ProviderError("provider_not_configured", f"{spec.label}: no API key saved (Settings → AI providers).", spec.label)
        chosen = (model or cfg.get("model") or "").strip()
        if need_model and not chosen and spec.kind != "gcloud":
            raise ProviderError("provider_not_configured", f"{spec.label}: choose a model first (Settings → AI providers).", spec.label)
        base = (base_url if base_url is not None and spec.custom_base else cfg.get("base_url")) or ""
        return Call(spec, key, chosen, base, cancel)

    # -- OCR assist: a model with vision reads crops the local OCR could not (toonix/api/scanner.py ocr_assist) --
    OCR_SYSTEM = ("You are an OCR engine for comic and webtoon lettering. You receive numbered images; each one is a crop "
                  "of a single speech balloon, caption or sound effect. For each image, transcribe EXACTLY the text "
                  "written in it, in its original language and alphabet: do not translate, do not correct, do not "
                  "explain. Join the lines of one image with a space and keep the punctuation. If an image has no "
                  "readable text, give an empty string. Answer only this JSON: "
                  "{\"items\": [{\"id\": \"1\", \"text\": \"...\"}, ...]} with one item per image.")
    OCR_PER_REQUEST = 8

    def read_images(self, pid: str, model: str, crops: list[bytes], source: str = "auto", tag: str | None = None) -> dict:
        """{texts: [str | None per crop], usage, provider, model}. None = not answered for that crop."""
        call = self._call(pid, model=model or None)
        if call.spec.kind == "gcloud":
            raise ProviderError("invalid_request", f"{call.spec.label} is a translation service and cannot read images.",
                                call.spec.label)
        hint = "" if source in ("auto", "", None) else f" The text is probably in this language: {source}."
        texts: list[str | None] = [None] * len(crops)
        usage = {"input_tokens": 0, "output_tokens": 0, "requests": 0, "cost": 0.0, "cost_source": None}
        for start in range(0, len(crops), self.OCR_PER_REQUEST):
            part = crops[start:start + self.OCR_PER_REQUEST]
            try:
                result = call.chat(self.OCR_SYSTEM + hint, f"Images 1 to {len(part)}, in this order.",
                                   200 + 160 * len(part), images=part)
            except ProviderError as exc:
                if exc.code in ("invalid_request", "provider_bad_response", "model_not_found"):
                    exc.message = f"{exc.message} Does this model accept images? Pick a model with vision in Settings → Cleaning · OCR."
                self.usage.add({"provider": call.spec.label, "provider_id": pid, "model": call.model, "kind": "ocr",
                                "lines": 0, "ok": False, "error": exc.code, "requests": 1})
                raise
            answers = _parse_lines(result.text)
            for i in range(len(part)):
                value = answers.get(str(i + 1))
                texts[start + i] = value.strip() if isinstance(value, str) else None
            cost, cost_source = self._cost(call, result.input_tokens, result.output_tokens, 0, result.cost)
            usage["input_tokens"] += result.input_tokens
            usage["output_tokens"] += result.output_tokens
            usage["requests"] += 1
            usage["cost"] = None if cost is None or usage["cost"] is None else usage["cost"] + cost
            usage["cost_source"] = cost_source or usage["cost_source"]
            self.usage.add({"provider": call.spec.label, "provider_id": pid, "model": call.model, "kind": "ocr", "batch": tag,
                            "lines": sum(t is not None for t in texts[start:start + len(part)]), "ok": True,
                            "input_tokens": result.input_tokens, "output_tokens": result.output_tokens, "requests": 1,
                            "cost": cost, "cost_source": cost_source})
        return {"texts": texts, "usage": usage, "provider": call.spec.label, "model": call.model}

    def ocr_estimate(self, pid: str, model: str, sizes: list[tuple[int, int]]) -> dict:
        """Approximate tokens and cost of read_images for crops of these sizes (w, h), before anything is sent.
        Image tokens follow the common rule of about w*h/750 per image; providers count differently: approximate."""
        call = self._call(pid, model=model or None)
        requests = math.ceil(len(sizes) / self.OCR_PER_REQUEST) if sizes else 0
        input_tokens = sum(max(85, round(w * h / 750)) for w, h in sizes) + 180 * requests
        output_tokens = 40 * len(sizes)
        cost, cost_source = self._cost(call, input_tokens, output_tokens, 0, None)
        return {"provider": call.spec.label, "model": call.model, "crops": len(sizes), "requests": requests,
                "input_tokens": input_tokens, "output_tokens": output_tokens,
                "cost": round(cost, 6) if cost is not None else None, "cost_source": cost_source}

    def resolve(self, engine: str) -> str:
        """'api' -> default provider id; 'api:<id>' -> id; 'api:auto' -> first router candidate (estimates)."""
        if engine == "api:auto" and self.router_mode() == "manual":
            engine = "api"                           # manual mode: the default provider, no router
        if engine == "api:auto":
            order = self.candidates()
            if not order:
                raise ProviderError("provider_not_configured", self._no_candidate())
            return order[0]
        pid = engine.split(":", 1)[1] if ":" in engine else self._load()["default"]
        if not pid:
            raise ProviderError("provider_not_configured", "No default translation provider: add a key in Settings → AI providers.")
        self._spec(pid)
        return pid

    def list_models(self, pid: str, api_key: str | None = None, base_url: str | None = None,
                    purpose: str = "translation") -> list[dict]:
        """purpose "translation": only models that can translate, ranked (toonix/core/model_ranking.py);
        "all": every listed model with a `translation` flag (nothing is hidden for other features)."""
        from .model_ranking import history_by_model, mark_all, rank_for_translation
        call = self._call(pid, api_key=api_key, base_url=base_url, need_model=False)
        listed = call.models()
        if call.spec.kind == "gcloud":                   # a translation service (nmt/base), not an AI model list
            models = listed
        else:
            models = mark_all(listed) if purpose == "all" else rank_for_translation(
                listed, history_by_model(self.usage.entries(), pid))
            from .content_policy import adult_policy
            for m in models:                         # +18: information next to each model, never part of the ranking
                m["adult"] = adult_policy(pid, str(m.get("id") or ""))
        for m in models:
            if (pid, m.get("id")) in self._unavailable:
                m["unavailable"] = True
        priced = {m["id"]: {"in": m["price_in"], "out": m["price_out"]} for m in models if "price_in" in m}
        if priced and not api_key:                   # keep the provider's own price list for estimates
            with self._lock:
                data = self._load()
                data["providers"].setdefault(pid, {})["pricing"] = priced
                self._save(data)
        return models

    def test(self, pid: str, api_key: str | None = None, model: str | None = None, base_url: str | None = None,
             target: str = "pt-BR") -> dict:
        """Adds `state`: not_configured | invalid_key | unauthorized | connected | key_not_checked | model_available |
        model_unavailable | model_incompatible | rate_limited | no_quota | unreachable | temporary_failure | error.
        Failures raise ProviderError with `.state` set."""
        self._clear_unavailable(pid)                 # a fresh test is the way to retry a marked model
        started = time.perf_counter()
        try:
            call = self._call(pid, api_key=api_key, model=model, base_url=base_url, need_model=False)
            if not call.model and call.spec.kind != "gcloud":
                call.models()                        # key accepted by the provider, no model to try yet
                # ...except where the list is public: never say "key accepted" for a key nobody checked
                state = "key_not_checked" if pid in PUBLIC_MODEL_LIST else "connected"
                return {"ok": True, "state": state, "provider": call.spec.label, "model": "", "sample": [],
                        "translations": [], "usage": {}, "latency_ms": int((time.perf_counter() - started) * 1000)}
            sample = ["Where is my sword?", "It's broken."]
            result = self._run(call, sample, "en", target, None, None, tag="test")
        except ProviderError as exc:
            exc.state = _test_state(exc)
            raise
        return {"ok": True, "state": "model_available", "provider": call.spec.label, "model": call.model,
                "sample": sample, "translations": result["translations"], "usage": result["usage"],
                "latency_ms": int((time.perf_counter() - started) * 1000)}

    # -- translation --
    def translate(self, engine: str, texts: list[str], source: str, target: str, glossary=None,
                  context_pairs: list[tuple[str, str]] | None = None, cancel=None, model: str | None = None,
                  tag: str | None = None, revision: dict | None = None, examples: list | None = None) -> dict:
        """revision = {"instruction": str, "current": [translation per text]}: asks the model to revise, not translate anew.
        examples = [{"original", "translation"}] approved by a human (Translation Memory): reference for the model."""
        if engine == "api:auto" and self.router_mode() != "manual":
            return self._route(texts, source, target, glossary, context_pairs, cancel, tag, revision, examples)
        pid = self.resolve(engine)                   # api:auto in manual mode resolves to the default provider
        call = self._call(pid, model=model, cancel=cancel)
        return self._run(call, texts, source, target, glossary, context_pairs, tag=tag, revision=revision, examples=examples)

    # -- Smart AI Router (engine "api:auto"); manual "api:<id>" never comes here and never switches --
    def _order(self, data: dict) -> list[str]:
        saved = [p for p in (data.get("router") or {}).get("priority") or [] if p in PROVIDERS]
        return list(dict.fromkeys(saved + list(PROVIDERS)))

    @staticmethod
    def _rate(cfg: dict) -> float | None:
        """Known price per million (input + output) or None; the user's price wins over the provider's list."""
        pin, pout = cfg.get("price_in"), cfg.get("price_out")
        if pin is None:
            listed = (cfg.get("pricing") or {}).get(cfg.get("model"))
            pin, pout = (listed["in"], listed["out"]) if listed else (None, None)
        return None if pin is None else pin + (pout or 0)

    def router_mode(self) -> str:
        return (self._load().get("router") or {}).get("mode", "auto")

    def candidates(self) -> list[str]:
        """Providers the router may use, in order: key saved, not switched off, model chosen (gcloud needs none)."""
        data = self._load()
        cfgs = data["providers"]
        order = [p for p in self._order(data) if self._why(p, cfgs.get(p, {})) is None]
        if self.router_mode() == "economy":         # cheapest KNOWN price first; unknown prices keep the user's order
            order.sort(key=lambda p: (self._rate(cfgs[p]) is None, self._rate(cfgs[p]) or 0))
        return order

    def _why(self, pid: str, cfg: dict) -> str | None:
        """_missing() with the real state of the key in the secret store."""
        return _missing(PROVIDERS[pid], cfg, self._has_secret(pid, cfg) if cfg.get("key_mask") else True)

    def _no_candidate(self) -> str:
        """NO_CANDIDATE plus what each provider with a key still lacks (never a key or secret)."""
        cfgs = self._load()["providers"]
        notes = [f"{spec.label}: {why}" for spec in PROVIDERS.values()
                 if cfgs.get(spec.id, {}).get("key_mask") and (why := self._why(spec.id, cfgs[spec.id]))]
        return NO_CANDIDATE + (" Situação: " + "; ".join(notes) + "." if notes else " Nenhuma chave salva ainda.")

    def router_public(self) -> dict:
        data = self._load()
        router = data.get("router") or {}
        eligible = set(self.candidates())
        rows = []
        for pid in self._order(data):
            cfg, spec = data["providers"].get(pid, {}), PROVIDERS[pid]
            present = self._has_secret(pid, cfg)
            rows.append({"id": pid, "label": spec.label, "has_key": present, "model": cfg.get("model") or "",
                         "key_missing": bool(cfg.get("key_mask")) and not present,
                         "enabled": cfg.get("enabled", True) is not False, "eligible": pid in eligible, "unit": spec.unit,
                         "price_per_million": self._rate(cfg), "missing": self._why(pid, cfg)})
        return {"mode": router.get("mode", "auto"), "priority": [r["id"] for r in rows], "providers": rows,
                "unavailable": [{"provider": p, "model": m, "code": c} for (p, m), (c, _) in list(self._unavailable.items())]}

    def set_router(self, body: dict) -> dict:
        with self._lock:
            data = self._load()
            router = data.setdefault("router", {"mode": "auto", "priority": []})
            if "mode" in body:
                if body["mode"] not in ("auto", "economy", "manual"):
                    raise ProviderError("invalid_request", "mode must be auto, economy or manual.")
                router["mode"] = body["mode"]
            if "priority" in body:
                prio = body["priority"]
                if not isinstance(prio, list) or any(p not in PROVIDERS for p in prio):
                    raise ProviderError("invalid_request", "priority must be a list of known provider ids.")
                router["priority"] = list(dict.fromkeys(prio))
            if "enabled" in body:
                flags = body["enabled"]
                if not isinstance(flags, dict) or any(p not in PROVIDERS or not isinstance(v, bool) for p, v in flags.items()):
                    raise ProviderError("invalid_request", "enabled must map provider ids to true/false.")
                for pid, value in flags.items():
                    data["providers"].setdefault(pid, {})["enabled"] = value
            self._save(data)
        return self.router_public()

    def _route(self, texts, source, target, glossary, context_pairs, cancel, tag, revision=None, examples=None) -> dict:
        """Uses the first working candidate and STAYS on it for the batch `tag`. Switches only on a provider error;
        each provider is tried at most once per call; lines already translated are never sent again."""
        order = self.candidates()
        if not order:
            raise ProviderError("provider_not_configured", self._no_candidate())
        if cancel is not None and cancel.is_set():       # cancelled before the first provider: nothing was sent
            return {"translations": ["" if not (t and t.strip()) else None for t in texts],
                    "detected": None if source == "auto" else source, "detected_name": None, "target": target, "provider": "",
                    "provider_id": "", "failed": 0, "engine": "api:auto", "model": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0, "characters": 0, "requests": 0, "cost": 0.0, "cost_source": None},
                    "attempts": [], "pending": [i for i, t in enumerate(texts) if t and t.strip()], "cancelled": True,
                    "warning": None, "error_code": None}
        stuck = self._sticky.get(tag) if tag else None
        if stuck in order:
            order.remove(stuck)
            order.insert(0, stuck)
        out: list[str | None] = ["" if not (t and t.strip()) else None for t in texts]
        want = [i for i, o in enumerate(out) if o is None]
        attempts, used, last = [], [], None
        usage = {"input_tokens": 0, "output_tokens": 0, "characters": 0, "requests": 0, "cost": 0.0, "cost_source": None}
        detected, cancelled = None, False
        for pid in order:
            if not want or (cancel is not None and cancel.is_set()):
                break
            try:
                call = self._call(pid, cancel=cancel)
                sub = revision and {**revision, "current": [revision["current"][i] for i in want]}
                res = self._run(call, [texts[i] for i in want], source, target, glossary, context_pairs, tag=tag, revision=sub,
                                examples=examples)
            except ProviderError as exc:
                attempts.append({"provider": pid, "code": exc.code})
                last = exc
                continue
            for i, value in zip(want, res["translations"]):
                if value is not None:
                    out[i] = value
            got = sum(1 for i in want if out[i] is not None)
            if got:
                used.append((call.spec.label, call.model, pid, got))
                detected = detected or res["detected"]
                if tag:
                    self._sticky[tag] = pid
                    while len(self._sticky) > 200:
                        self._sticky.pop(next(iter(list(self._sticky))), None)
            for k in ("input_tokens", "output_tokens", "characters", "requests"):
                usage[k] += res["usage"][k]
            usage["cost"] = None if usage["cost"] is None or res["usage"]["cost"] is None else usage["cost"] + res["usage"]["cost"]
            usage["cost_source"] = res["usage"]["cost_source"] or usage["cost_source"]
            want = [i for i in want if out[i] is None]
            attempts.append({"provider": pid, "code": res["error_code"] or "ok"})
            cancelled = res["cancelled"]
            if res["error_code"] and want:
                last = ProviderError(res["error_code"], res["warning"] or "", call.spec.label)
                continue
            break                                   # fine, or lines the model skipped: not a provider failure
        if not used and want and not cancelled:      # cancelled: return the pending lines, it is not an error
            error = last or ProviderError("provider_bad_response", "Smart AI Router: no provider translated a line.")
            error.attempts = attempts
            raise error
        usage["cost"] = round(usage["cost"], 6) if usage["cost"] is not None else None
        top = max(used, key=lambda u: u[3], default=("", None, "", 0))
        label = " + ".join(f"{u[0]} · {u[1]}" if u[1] else u[0] for u in used)
        # lines refused by every provider's content policy are FAILED with that reason (retry-able, never hidden);
        # any other stop leaves them pending (not sent yet)
        blocked = bool(want) and last is not None and last.code == "content_blocked" and not cancelled
        halted = bool(want) and not blocked and (cancelled or (last is not None and attempts[-1]["code"] != "ok"))
        reported = last if (halted or blocked) else None
        return {"translations": out, "detected": detected or (None if source == "auto" else source), "detected_name": None,
                "target": target, "provider": label, "provider_id": top[2], "failed": 0 if halted else len(want),
                "engine": "api:auto", "model": top[1] or None, "usage": usage, "attempts": attempts,
                "pending": sorted(want) if halted else [], "cancelled": cancelled,
                "warning": reported.message if reported else None, "error_code": reported.code if reported else None}

    def _cost(self, call: Call, input_tokens: int, output_tokens: int, characters: int, reported: float | None):
        if reported is not None:
            return reported, "provider"
        cfg = self._load()["providers"].get(call.spec.id, {})
        if cfg.get("price_in") is not None:
            if call.spec.unit == "characters":
                return characters * cfg["price_in"] / 1e6, "your price"
            if cfg.get("price_out") is not None:
                return (input_tokens * cfg["price_in"] + output_tokens * cfg["price_out"]) / 1e6, "your price"
        listed = (cfg.get("pricing") or {}).get(call.model)
        if listed and call.spec.unit == "tokens":
            return (input_tokens * listed["in"] + output_tokens * listed["out"]) / 1e6, "provider price list"
        return None, None

    def _worked_with_other_model(self, call: Call) -> bool:
        """A request to ANOTHER model of this provider has succeeded before (local usage history, no new request)."""
        return any(e.get("provider_id") == call.spec.id and e.get("ok", True) and e.get("requests")
                   and e.get("model") and e.get("model") != call.model for e in self.usage.entries())

    def _run(self, call: Call, texts: list[str], source: str, target: str, glossary, context_pairs, tag=None, revision=None,
             examples=None) -> dict:
        from .translator import _letters_upper, _sentence_case
        from .local_mt import _upper_keep_urls
        mark = self._unavailable.get((call.spec.id, call.model))
        if mark:                                     # known dead for this session: fail with zero requests
            raise ProviderError(mark[0], mark[1], call.spec.label)
        cleaned = [re.sub(r"[ \t]+", " ", t or "").strip() for t in texts]
        out: list[str | None] = ["" if not t else None for t in cleaned]
        pending: list[int] = []
        usage = {"input_tokens": 0, "output_tokens": 0, "characters": 0, "requests": 0, "cost": None, "cost_source": None}
        reported_cost: float | None = None
        caps = {i: _letters_upper(t) for i, t in enumerate(cleaned) if t}
        items = [(i, _sentence_case(t) if caps[i] else t) for i, t in enumerate(cleaned) if t]
        error: ProviderError | None = None
        detected = None
        blocked: list[int] = []                      # lines this model's content policy refused
        try:
            if call.spec.kind == "gcloud":
                for chunk in _chunks(items, 100, 20000):
                    if call.cancel is not None and call.cancel.is_set():
                        pending += [i for i, _ in chunk]
                        continue
                    queries = [glossary.apply(t)[0] if glossary is not None else t for _, t in chunk]
                    translated, detected = call.gcloud_translate(queries, source, target)
                    usage["requests"] += 1
                    usage["characters"] += sum(len(q) for q in queries)
                    for (i, _), value in zip(chunk, translated):
                        out[i] = value
            else:
                self._run_llm(call, items, source, target, glossary, list(context_pairs or []), out, pending, usage, revision,
                              blocked, examples)
                reported_cost = usage.pop("_reported_cost", None)
            if blocked:                              # a FAILURE of those lines (not pending): the router tries another model
                error = ProviderError("content_blocked", usage.get("_blocked_reason") or
                                      f"{call.spec.label}: the provider's content policy did not allow some lines.",
                                      call.spec.label)
        except ProviderError as exc:
            error = exc
            if exc.code == "model_unavailable_for_account" and self._worked_with_other_model(call):
                exc.message = _only_this_model(exc.message, call.spec.label)
            if exc.code in ("model_unavailable_for_account", "model_not_found"):
                self._unavailable[(call.spec.id, call.model)] = (exc.code, exc.message)
        usage.pop("_blocked_reason", None)
        cost, source_of_cost = self._cost(call, usage["input_tokens"], usage["output_tokens"], usage["characters"], reported_cost)
        usage["cost"], usage["cost_source"] = (round(cost, 6) if cost is not None else None), source_of_cost
        done = sum(1 for i, _ in items if out[i] is not None)
        if error is None and items and done == 0 and not pending:
            # The provider answered (so key and model work) but not one line was readable. A provider failure,
            # so the router tries the next one; never "ok", never "not configured".
            error = ProviderError("provider_bad_response",
                                  f"{call.spec.label}: the model “{call.model or '?'}” answered, but no line came back "
                                  "in the expected format. Try again or choose another model in Settings → AI providers.",
                                  call.spec.label)
        self.usage.add({"provider": call.spec.label, "provider_id": call.spec.id, "model": call.model or None,
                        "target": target, "batch": tag, "lines": done, "ok": error is None,
                        **{k: usage[k] for k in ("input_tokens", "output_tokens", "characters", "requests", "cost", "cost_source")},
                        **({"error": error.code} if error else {})})
        if error is not None:
            if done == 0:
                raise error
            # keep what was paid for; refused lines are failures, not "not sent yet"
            pending += [i for i, _ in items if out[i] is None and i not in pending and i not in blocked]
        for i in caps:
            value = out[i]
            if caps[i] and value:
                out[i] = _upper_keep_urls(value)
        failed = sum(1 for i, _ in items if out[i] is None and i not in pending)
        return {"translations": out, "detected": detected or (None if source == "auto" else source),
                "detected_name": None, "target": target, "provider": f"{call.spec.label} · {call.model}" if call.model else call.spec.label,
                "failed": failed, "engine": f"api:{call.spec.id}", "model": call.model or None, "usage": usage,
                "pending": sorted(set(pending)), "cancelled": bool(call.cancel is not None and call.cancel.is_set()),
                "warning": error.message if error is not None else None, "error_code": error.code if error else None}

    @staticmethod
    def _isolate_blocked(chunk, attempt, queue, blocked, usage, reason) -> None:
        """A refused chunk is split in halves until the refused lines are alone: the others still get translated,
        the refused ones are recorded (never retried on the same model, never rewritten or worked around)."""
        usage["_blocked_reason"] = reason
        if len(chunk) > 1:
            half = len(chunk) // 2
            queue[:0] = [(chunk[:half], attempt), (chunk[half:], attempt)]
        else:
            blocked.append(chunk[0][0])

    def _run_llm(self, call: Call, items, source, target, glossary, context, out, pending, usage, revision=None,
                 blocked=None, examples=None) -> None:
        blocked = blocked if blocked is not None else []
        system = _system_prompt(source, target)
        note = " ".join(str((revision or {}).get("instruction") or "").split())[:500]
        if note:
            system += ("\nREVISION: each line may carry \"current\" (the present translation). The user's \"instruction\" "
                       "says how to improve it. Return the improved translation of every line in the same JSON format, "
                       "only the new translation, no comments.")
        current = (revision or {}).get("current") or []
        entries = glossary.entries if glossary is not None else []
        queue = [(chunk, 0) for chunk in _chunks(items, CHUNK_ITEMS, CHUNK_CHARS)]
        reported = None
        while queue:
            chunk, attempt = queue.pop(0)
            if call.cancel is not None and call.cancel.is_set():
                pending += [i for i, _ in chunk]
                continue
            joined = " ".join(t for _, t in chunk).lower()
            terms = [{"source": e["source"], "target": e["target"]} for e in entries
                     if e.get("source") and e["source"].lower() in joined][:80]
            ctx, size = [], 0
            for src, tr in reversed(context):
                size += len(src) + len(tr)
                if len(ctx) >= CONTEXT_LINES or size > CONTEXT_CHARS:
                    break
                ctx.insert(0, {"original": src, "translation": tr})
            payload = {"glossary": terms, "previous_context": ctx,
                       "lines": [{"id": str(i), "text": t, **({"current": current[i]} if note and i < len(current) and current[i] else {})}
                                 for i, t in chunk]}
            if note:
                payload["instruction"] = note
            if examples:
                payload["approved_examples"] = list(examples)
            chars = sum(len(t) for _, t in chunk)
            max_tokens = min(8192, 400 + 30 * len(chunk) + chars)
            try:
                result = call.chat(system, json.dumps(payload, ensure_ascii=False), max_tokens)
            except ProviderError as exc:
                if exc.code != "content_blocked":
                    raise
                usage["requests"] += 1
                self._isolate_blocked(chunk, attempt, queue, blocked, usage, exc.message)
                continue
            usage["requests"] += 1
            usage["input_tokens"] += result.input_tokens
            usage["output_tokens"] += result.output_tokens
            usage["characters"] += chars
            if result.cost is not None:
                reported = (reported or 0.0) + result.cost
            if REFUSAL_TEXT.search(result.text or "") and not _parse_lines(result.text):
                # a refusal sentence instead of the JSON: the same as a policy block, said in words
                self._isolate_blocked(chunk, attempt, queue, blocked, usage,
                                      f"{call.spec.label} · {call.model or '?'}: the model refused to translate this text "
                                      f"(“{result.text.strip()[:100]}”). Try another model or provider.")
                continue
            if not (result.text or "").strip():
                # Some reasoning models answer with an EMPTY message (all output in hidden reasoning). One more try
                # with a bigger budget; if it is empty again, stop with a clear error instead of counting every
                # line as "not translated".
                result = call.chat(system, json.dumps(payload, ensure_ascii=False), max(max_tokens * 2, 2048))
                usage["requests"] += 1
                usage["input_tokens"] += result.input_tokens
                usage["output_tokens"] += result.output_tokens
                if result.cost is not None:
                    reported = (reported or 0.0) + result.cost
            if not (result.text or "").strip():
                raise ProviderError("empty_response",
                                    f"{call.spec.label}: the model “{call.model or '?'}” returned an empty answer "
                                    "(it only reasoned). Choose another model in Settings → AI providers.",
                                    call.spec.label)
            got = _parse_lines(result.text)
            if result.truncated and len(chunk) > 1 and len(got) < len(chunk):
                half = len(chunk) // 2                                      # answer cut off: smaller pieces
                queue[:0] = [(chunk[:half], attempt), (chunk[half:], attempt)]
                continue
            missing = []
            for i, src in chunk:
                value = got.get(str(i))
                if isinstance(value, str) and value.strip():
                    out[i] = value.strip()
                    context.append((src, out[i]))
                else:
                    missing.append((i, src))
            if missing and attempt == 0:
                queue.insert(0, (missing, 1))                               # ask once more for the lines it skipped
        usage["_reported_cost"] = reported

    def estimate(self, engine: str, texts: list[str], model: str | None = None) -> dict:
        """Approximate size and cost BEFORE translating. Tokens are estimated (~3 characters per token
        plus the instructions); cost only when a price is known (provider list or the user's own)."""
        pid = self.resolve(engine)
        spec = self._spec(pid)
        cfg = self._load()["providers"].get(pid, {})
        chosen = (model or cfg.get("model") or "").strip()
        items = [t for t in texts if t and t.strip()]
        chars = sum(len(t) for t in items)
        chunks = max(1, math.ceil(len(items) / CHUNK_ITEMS)) if items else 0
        result = {"provider": spec.label, "provider_id": pid, "model": chosen or None, "lines": len(items),
                  "characters": chars, "unit": spec.unit, "requests": chunks, "approximate": True}
        if spec.unit == "characters":
            price = cfg.get("price_in")
            result.update(cost=(round(chars * price / 1e6, 6) if price is not None else None),
                          cost_source=("your price" if price is not None else None))
            return result
        tin = math.ceil(chars / 3) + 450 * chunks + 20 * len(items)
        tout = math.ceil(chars / 3 * 1.3) + 15 * len(items)
        result.update(input_tokens=tin, output_tokens=tout)
        if cfg.get("price_in") is not None and cfg.get("price_out") is not None:
            result.update(cost=round((tin * cfg["price_in"] + tout * cfg["price_out"]) / 1e6, 6), cost_source="your price")
        elif (cfg.get("pricing") or {}).get(chosen):
            p = cfg["pricing"][chosen]
            result.update(cost=round((tin * p["in"] + tout * p["out"]) / 1e6, 6), cost_source="provider price list")
        else:
            result.update(cost=None, cost_source=None)
        return result
