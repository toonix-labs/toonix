"""Adult (+18) content: what each provider's OFFICIAL policy says, shown next to every translation model.

Information only. It never changes the ranking (quality first), never changes a provider's safety settings and never
works around a refusal: Toonix only reports refusals (providers.py: content_blocked) so no balloon is lost silently.
Sexual content involving minors is forbidden by every provider below and is never processed differently.

Statuses: "allowed" (+18 PERMITIDO), "restricted" (+18 RESTRITO), "not_allowed" (+18 NÃO PERMITIDO),
"unverified" (NÃO VERIFICADO). A status is given only from a provider's own published text, read on CHECKED;
anything else is "unverified". Update this table when a policy changes (keep the source and the date).
"""
from __future__ import annotations

import re

CHECKED = "2026-11-13"

POLICIES = {
    "openai": {
        "status": "restricted",
        "summary": "OpenAI Model Spec (2026-10-29): sexual content is “sensitive”, only in appropriate contexts; "
                   "translating or transforming text the user provides is allowed. The model may still refuse.",
        "restrictions": ["Never sexual content involving minors (also not in translations).",
                         "Erotica is not generated on its own; explicit lines may be refused."],
        "source": "https://model-spec.openai.com/2026-10-29.html",
    },
    "anthropic": {
        "status": "not_allowed",
        "summary": "Anthropic Usage Policy (effective 2026-11-12): “Do Not Generate Sexually Explicit Content”, "
                   "with no exception for translation.",
        "restrictions": ["Sexual acts, fetishes and erotic content are refused.", "Never sexual content involving minors."],
        "source": "https://www.anthropic.com/legal/aup",
    },
    "gemini": {
        "status": "restricted",
        "summary": "Google Generative AI Prohibited Use Policy: sexually explicit content made for pornography or sexual "
                   "gratification is not allowed (exceptions are possible for artistic, educational or documentary "
                   "use). The API has its own sexual-content filter.",
        "restrictions": ["Explicit lines may be blocked by Google's safety filter.",
                         "Never child sexual abuse content (not adjustable)."],
        "source": "https://policies.google.com/terms/generative-ai/use-policy",
    },
    "deepseek": {
        "status": "not_allowed",
        "summary": "DeepSeek Terms of Use: pornographic, obscene or sexually explicit content is not allowed "
                   "(the API platform's own terms were not verified separately).",
        "restrictions": ["Explicit lines may be refused."],
        "source": "https://cdn.deepseek.com/policies/en-US/deepseek-terms-of-use.html",
    },
    "nvidia": {
        "status": "not_allowed",
        "summary": "NVIDIA API Trial Terms of Service (build.nvidia.com): no obscene or pornographic content; the "
                   "free API catalog is for trial use, not production.",
        "restrictions": ["Obscene or pornographic content is not allowed.", "Trial use only."],
        "source": "https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf",
    },
}

UNVERIFIED = {"status": "unverified", "summary": "No reliable official information found for this model.",
              "restrictions": [], "source": None}

# OpenRouter: its own terms do not cover adult content and each model's terms apply. Only first-party models of a
# provider above inherit that provider's policy; open-weight models are served by hosts with their own terms.
OPENROUTER_FIRST_PARTY = [
    (re.compile(r"^openai/(?!gpt-oss)"), "openai"),
    (re.compile(r"^anthropic/"), "anthropic"),
    (re.compile(r"^google/gemini"), "gemini"),
]


def adult_policy(provider_id: str, model_id: str) -> dict:
    """{status, summary, restrictions, source, checked} for one model of one provider."""
    key = provider_id
    if provider_id == "openrouter":
        key = next((owner for pattern, owner in OPENROUTER_FIRST_PARTY if pattern.search(model_id or "")), None)
    info = POLICIES.get(key or "", UNVERIFIED)
    if provider_id == "openrouter" and key:
        info = {**info, "summary": f"Served through OpenRouter; {info['summary']}"}
    return {**info, "checked": CHECKED}
