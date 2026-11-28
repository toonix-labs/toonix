"""Translation model list: capability filter from the provider's own data, and the WMT25-based ranking."""
from toonix.core.model_ranking import CATEGORIES, compatibility, evidence, mark_all, rank_for_translation


def test_provider_capability_data_decides_not_the_name():
    # OpenRouter-style metadata: an innocent name that only outputs images is out; a vision model that writes text is in
    painter = {"id": "acme/creative-v2", "input": ["text"], "output": ["image"]}
    reader = {"id": "acme/vision-pro", "input": ["text", "image"], "output": ["text"]}
    assert compatibility(painter) == (False, "provider")
    assert compatibility(reader) == (True, "provider")
    # Gemini: generateContent is required (embedding / image-only models do not have it or are image output)
    assert compatibility({"id": "gemini-embedding-001", "methods": ["embedContent"]})[0] is False
    assert compatibility({"id": "gemini-3-pro-image-preview", "methods": ["generateContent"]})[0] is False
    assert compatibility({"id": "gemini-2.5-pro", "methods": ["generateContent", "countTokens"]}) == (True, "provider")


def test_evidence_is_measured_only_for_wmt25_systems_and_estimates_are_labelled():
    assert evidence("gemini-2.5-pro") == {"kind": "measured", "system": "Gemini 2.5 Pro", "rank": 1, "source": evidence("gemini-2.5-pro")["source"]}
    assert evidence("openai/gpt-4.1")["rank"] == 1 and evidence("gpt-4.1-2025-04-14")["kind"] == "measured"
    assert evidence("claude-sonnet-4-20250514")["kind"] == "measured"
    assert evidence("claude-sonnet-4-5")["kind"] == "estimate" and "rank" not in evidence("claude-sonnet-4-5")
    assert evidence("claude-opus-5-5")["relation"] == "newer" and evidence("claude-haiku-4-5")["relation"] == "smaller"
    assert evidence("claude-3-5-sonnet-20241022")["kind"] == "none"            # older, never "newer than Claude 4"
    assert evidence("deepseek-chat-v3-0324")["kind"] == "measured" and evidence("deepseek-chat")["kind"] == "estimate"
    assert evidence("gpt-4.1-mini")["relation"] == "smaller" and evidence("gpt-5")["relation"] == "newer"
    assert evidence("some-new-model-7b") == {"kind": "none"}


def test_ranking_order_categories_and_nothing_compatible_is_hidden():
    listed = [
        {"id": "acme/tiny-7b", "output": ["text"], "price_in": 0.05, "price_out": 0.1},         # cheap, no benchmark
        {"id": "acme/unknown-large", "output": ["text"]},                                        # no data at all
        {"id": "google/gemini-2.5-pro", "output": ["text"], "structured": True, "price_in": 1.25, "price_out": 10},
        {"id": "anthropic/claude-sonnet-4", "output": ["text"], "structured": True},
        {"id": "qwen/qwen3-235b-a22b", "output": ["text"], "price_out": 0.6},
        {"id": "openai/gpt-image-1", "input": ["text"], "output": ["image"]},                   # not a translator
    ]
    ranked = rank_for_translation(listed)
    ids = [m["id"] for m in ranked]
    assert "openai/gpt-image-1" not in ids and len(ids) == 5                     # every compatible model stays
    assert ids[0] == "google/gemini-2.5-pro" and ranked[0]["category"] == "recommended" and ranked[0]["position"] == 1
    assert {m["id"]: m["category"] for m in ranked} == {
        "google/gemini-2.5-pro": "recommended", "anthropic/claude-sonnet-4": "good",
        "qwen/qwen3-235b-a22b": "economical", "acme/tiny-7b": "economical", "acme/unknown-large": "alternative"}
    assert [CATEGORIES.index(m["category"]) for m in ranked] == sorted(CATEGORIES.index(m["category"]) for m in ranked)
    assert ranked[-1]["evidence"] == {"kind": "none"}                            # no invented score


def test_all_mode_keeps_every_model_for_other_features():
    listed = [{"id": "gpt-4.1"}, {"id": "dall-e-3"}, {"id": "acme/vision", "output": ["text"], "input": ["image", "text"]}]
    flagged = mark_all(listed)
    assert [m["id"] for m in flagged] == ["gpt-4.1", "dall-e-3", "acme/vision"]
    assert [m["translation"] for m in flagged] == [True, False, True]


def test_your_own_results_break_ties_and_are_shown():
    from toonix.core.model_ranking import history_by_model
    log = [{"provider_id": "nvidia", "model": "b/model", "ok": True, "lines": 40},
           {"provider_id": "nvidia", "model": "b/model", "ok": True, "lines": 10},
           {"provider_id": "nvidia", "model": "a/model", "ok": False, "lines": 0},
           {"provider_id": "openai", "model": "a/model", "ok": True, "lines": 99}]          # other provider: ignored
    history = history_by_model(log, "nvidia")
    assert history == {"b/model": {"requests": 2, "ok": 2, "lines": 50}, "a/model": {"requests": 1, "ok": 0, "lines": 0}}
    ranked = rank_for_translation([{"id": "a/model"}, {"id": "b/model"}, {"id": "c/model"}], history)
    assert [m["id"] for m in ranked] == ["b/model", "c/model", "a/model"]   # all "no data": proven, untried, failed
    assert ranked[0]["history"]["lines"] == 50 and "history" not in ranked[1]