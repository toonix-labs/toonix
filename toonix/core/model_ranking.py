"""Which listed AI models can translate, and in what order to suggest them (Settings -> Translation providers).

A recommendation layer only: nothing is removed from the providers, any compatible model can still be typed or
picked, the user's chosen model is never changed, and other features can ask for the full list (`all`).

1. Compatibility (text in, text out), from the provider's own data when it sends any:
   - OpenRouter: architecture.output_modalities / input_modalities (+ supported_parameters for JSON output);
   - Gemini: supportedGenerationMethods must include generateContent;
   - Anthropic: its models API serves only text-output chat models (provider documentation);
   - OpenAI-compatible lists without capability data (OpenAI, NVIDIA, DeepSeek): only the name can exclude
     image/audio/video/embedding/moderation models, and the entry is marked "capability not reported: use Test".
2. Ranking evidence: the human evaluation of the WMT25 General Machine Translation shared task
   (Kocmi et al., "Findings of the WMT25 General Machine Translation Shared Task: Time to Stop Evaluating on
   Easy Test Sets", ACL Anthology 2025.wmt-1.22, Table 3 "best rank" of the systems added by the organizers).
   Only the systems measured there get a measured rank. A newer version or a smaller variant of a measured
   family is shown as an ESTIMATE; anything else has no benchmark data. No score is invented.
3. Cost: only prices the provider sends (OpenRouter) or the user typed; otherwise unknown.
"""
from __future__ import annotations

import re

WMT25_SOURCE = "WMT25 human evaluation (Kocmi et al., ACL 2025, 2025.wmt-1.22)"

# Systems of WMT25 with their best rank cluster (1 = top). (family regex, system name, best rank)
WMT25 = [
    (r"gemini-2\.5-pro", "Gemini 2.5 Pro", 1),
    (r"gpt-4\.1(?!-mini|-nano)", "GPT-4.1", 1),
    (r"claude-(?:opus|sonnet)-4(?:-20\d{6})?$", "Claude 4", 2),
    (r"mistral-medium", "Mistral Medium", 2),
    (r"deepseek-(?:chat-)?v3(?:-\d{4})?$", "DeepSeek V3", 2),
    (r"command-a(?:-|$)", "Command A", 3),
    (r"llama-4-maverick", "Llama 4 Maverick", 4),
    (r"gemma-3-27b", "Gemma 3 27B", 6),
    (r"qwen3-235b", "Qwen3 235B", 6),
]
# Newer generations / lighter variants of measured families: shown as estimates, never with a rank.
#   (regex, measured family it derives from, "newer" | "smaller")
ESTIMATES = [
    (r"gemini-(?:[3-9]|2\.[6-9])[\w.]*-pro", "Gemini 2.5 Pro", "newer"),
    (r"gemini-[\w.]*(?:flash|lite)", "Gemini 2.5 Pro", "smaller"),
    (r"gpt-4\.1-(?:mini|nano)", "GPT-4.1", "smaller"),
    (r"gpt-[5-9](?:\.\d+)?-(?:mini|nano)", "GPT-4.1", "smaller"),
    (r"gpt-[5-9](?:\.\d+)?(?:$|-(?!mini|nano))", "GPT-4.1", "newer"),
    # 4.1+, 5.x...; never 3.x; "4-20250514" is the measured Claude 4 (a date, not a version)
    (r"claude-(?!3[-.])(?:opus|sonnet|fable)-(?:4[-.][1-9](?!\d)|[5-9](?!\d))", "Claude 4", "newer"),
    (r"claude-haiku", "Claude 4", "smaller"),
    (r"deepseek-(?:chat$|reasoner|(?:chat-)?v3[.-][1-9](?!\d{3})|v[4-9]|r\d)", "DeepSeek V3", "newer"),
    (r"qwen3-(?!235b)", "Qwen3 235B", "smaller"),
    (r"gemma-3-(?!27b)\d+b", "Gemma 3 27B", "smaller"),
]

# Never translation models (the name is all OpenAI-style lists give): images, audio, video, embeddings, safety.
NON_TEXT = re.compile(r"dall-e|gpt-image|imagen|image-gen|-image(?:-|$)|flux|stable-diffusion|sdxl|tts|text-to-speech|"
                      r"audio|realtime|transcribe|whisper|speech|asr|sora|veo|video|embed|rerank|moderat|guard|safety|"
                      r"reward|classif|detect|-live(?:-|$)", re.I)

CATEGORIES = ("recommended", "good", "economical", "alternative")


def compatibility(model: dict) -> tuple[bool, str]:
    """(can translate, basis) for one listed model."""
    mid = str(model.get("id") or "")
    if isinstance(model.get("output"), list):              # provider-reported modalities
        ok = "text" in model["output"] and (not model.get("input") or "text" in model["input"])
        return ok and not NON_TEXT.search(mid), "provider"
    if isinstance(model.get("methods"), list):             # Gemini
        return "generateContent" in model["methods"] and not NON_TEXT.search(mid), "provider"
    return not NON_TEXT.search(mid), "name"                 # no capability data: test it before relying on it


def evidence(model_id: str) -> dict:
    mid = model_id.lower().split("/")[-1]                  # "openai/gpt-4.1" -> "gpt-4.1"
    for pattern, system, rank in WMT25:
        if re.search(pattern, mid):
            return {"kind": "measured", "system": system, "rank": rank, "source": WMT25_SOURCE}
    for pattern, system, how in ESTIMATES:
        if re.search(pattern, mid):
            return {"kind": "estimate", "system": system, "relation": how, "source": WMT25_SOURCE}
    return {"kind": "none"}


def _price_out(model: dict) -> float | None:
    value = model.get("price_out")
    return float(value) if isinstance(value, (int, float)) else None


def _category(model: dict, ev: dict) -> str:
    cheap = (p := _price_out(model)) is not None and p <= 1.0          # USD per 1M output tokens, provider price
    if ev["kind"] == "measured":
        if ev["rank"] <= 1:
            return "recommended"
        if ev["rank"] <= 4:
            return "good"
        return "economical" if cheap else "alternative"
    if ev["kind"] == "estimate":
        if ev["relation"] == "newer":
            parent = next(r for _, s, r in WMT25 if s == ev["system"])
            return "recommended" if parent <= 1 else "good"
        return "economical" if cheap else "alternative"    # lighter variant: "economical" only with a real price
    return "economical" if cheap else "alternative"


def history_by_model(entries: list[dict], provider_id: str) -> dict[str, dict]:
    """The user's own results with each model of this provider (translate-usage.jsonl): requests, ok, lines."""
    out: dict[str, dict] = {}
    for e in entries:
        if e.get("provider_id") != provider_id or not e.get("model") or e.get("kind") == "ocr":   # translation only
            continue
        h = out.setdefault(e["model"], {"requests": 0, "ok": 0, "lines": 0})
        h["requests"] += 1
        h["ok"] += 1 if e.get("ok") else 0
        h["lines"] += int(e.get("lines") or 0)
    return out


def rank_for_translation(models: list[dict], history: dict[str, dict] | None = None) -> list[dict]:
    """Compatible models only, best first, each with category/position/quality/cost/basis fields added.
    `history` (history_by_model): the user's own success rate breaks ties inside a category."""
    out = []
    for model in models:
        ok, basis = compatibility(model)
        if not ok:
            continue
        ev = evidence(str(model.get("id") or ""))
        entry = {**model, "category": _category(model, ev), "evidence": ev, "capability": basis}
        if history and model.get("id") in history:
            entry["history"] = history[model["id"]]
        out.append(entry)

    def key(m):
        # inside a category: measured (WMT25 rank), then proven on YOUR chapters, then estimates, then the rest;
        # a model that only failed for you goes after the untried ones
        ev = m["evidence"]
        measured = ev["rank"] if ev["kind"] == "measured" else 99
        price = _price_out(m)
        h = m.get("history")
        used_ok = (-(h["ok"] / h["requests"]) if h["ok"] else 1) if h and h["requests"] else 0
        return (CATEGORIES.index(m["category"]), measured, used_ok, ev["kind"] != "estimate", not m.get("structured", False),
                price if price is not None else float("inf"), str(m.get("id")))

    out.sort(key=key)
    for position, m in enumerate(out, 1):
        m["position"] = position
    return out


def mark_all(models: list[dict]) -> list[dict]:
    """Every listed model, with `translation: bool` (for features other than translation)."""
    return [{**m, "translation": compatibility(m)[0]} for m in models]
