# Translation providers (BYOK)

Your own API keys, used ONLY for translation, through the existing tools (Translate page, ↻ Tr on one
region, Translate chapter, Retranslate chapter). Settings → Translation providers.

| Provider | Wire format | Models | Billing unit | Cost reported |
|---|---|---|---|---|
| OpenAI (custom URL = any OpenAI-compatible server) | `/chat/completions`, Bearer | listed by the API | tokens | no (your prices) |
| Anthropic Claude | `/v1/messages`, `x-api-key` | listed | tokens | no (your prices) |
| Google Gemini | `/v1beta/models/{m}:generateContent`, `x-goog-api-key` | listed | tokens | no (your prices) |
| DeepSeek | OpenAI-compatible | listed | tokens | no (your prices) |
| OpenRouter | OpenAI-compatible, `usage.include` | listed with prices | tokens | yes (per request) |
| NVIDIA (build.nvidia.com, free tier with limits) | OpenAI-compatible, `integrate.api.nvidia.com/v1` | listed (includes retired ones → 410) | tokens | no (your prices) |
| Google Cloud Translation v2 | `/language/translate/v2` | `nmt` / `base` | characters | no (your price) |

Add a provider: one `ProviderSpec` in `toonix/core/providers.py` (`kind` = openai | anthropic | gemini | gcloud).

- Keys: Windows Credential Manager (ctypes), Linux keyring, else `data/secrets/api-keys.json` (0600).
  Never in `.wcu`, logs, the browser or `data/translate-providers.json` (that file has only model/URL/prices + a mask).
- Engine setting `api` = default provider, `api:<id>` = a specific one. Region results keep `engine` and `model`.
- Lines go as JSON with ids (one answer per id; missing ids asked once more; answers cut by the output
  limit are split and retried), with the glossary terms that occur and the last 12 lines of the 2 previous pages
  (same target language) as context. Chunks: 30 lines / 3500 chars.
- Errors: `auth_failed` 401, `quota_exceeded` 402, `rate_limited` 429 (retried twice, Retry-After honoured),
  `model_not_found` 404, `provider_not_configured` 409, `provider_unavailable`/`unreachable` 502. Keys are scrubbed.
- Usage: `data/translate-usage.jsonl` (`GET/DELETE /api/translate/usage`). Estimate: `POST /api/batches/{id}/translate/estimate`
  (tokens ≈ chars/3 + instructions; cost only from the provider's price list or prices you entered).
- Stop: `POST /api/batches/{id}/translate/cancel` (checked between requests; translated lines are kept).
- `model_unavailable_for_account` 404: NVIDIA answered "Function id ... Specified function in account is not found". The model is not
  enabled for this account/key. Check that the account has "Public API Endpoints" access at build.nvidia.com, that the key was generated
  there, or pick another model (it may have been retired). The model is then marked unavailable for the session (no more requests,
  `unavailable: true` in the model list) until you save a new key or model, or press Test connection.
  When another model of the same provider has already answered with this key (local usage history, no extra request),
  the message says so instead: the key and the account's API access work, and this one model is not served to the
  account (e.g. NVIDIA lists models whose catalog page is gone). Pick another model.
- Saved key missing from the secret store: `translate-providers.json` keeps only a mask, so after reinstalling Windows
  or restoring a backup the mask can survive while the Credential Manager entry is gone. `has_key` reflects the
  secret store (not the mask), `key_missing: true` marks this case, the router skips the provider (zero requests) and
  says "a chave salva antes não está neste computador", and a call returns `provider_not_configured` with the same
  advice. Nothing in the config is changed: pasting the key again and pressing Save restores it.
- Test connection without a model: the key is checked by listing the provider's models (`connected` = key accepted).
  NVIDIA answers that list without checking the key (HTTP 200 for a wrong key or none, measured 2026-11-30), so for
  NVIDIA the state is `key_not_checked` ("checks the key only when it translates"): pick a model and test again; only
  a translation proves the key (a wrong key then gives `invalid_key`, 401). List: `PUBLIC_MODEL_LIST` in
  `toonix/core/providers.py`.
- Test connection returns `state`: `not_configured`, `invalid_key` (401), `unauthorized` (403), `connected` (key accepted, no model tried),
  `model_available`, `model_unavailable`, `temporary_failure` (429, 5xx, timeout, network). A saved key alone proves nothing.

## Smart AI Router (AI Manager) - engine `api:auto`
- Settings, section "Artificial Intelligence → AI Manager": Auto / Economy / Manual, on/off per provider, priority (up/down buttons), Test,
  connection state and known price. Config lives in `translate-providers.json` (`router: {mode, priority}`, `enabled` per provider; no keys).
  API: `GET/PUT /api/translate/router` (`{mode?, priority?, enabled?: {id: bool}}`).
- Candidates: key saved, not switched off, model chosen (Google Cloud needs none). Order = `priority`, then the remaining providers.
- `api:auto` uses the first candidate that works and stays on it for the batch (`tag`, in memory). It switches only on a provider error:
  `rate_limited` (after the Retry-After wait), `provider_unavailable`, `provider_unreachable` (incl. timeout), `model_not_found`,
  `model_unavailable_for_account`, `empty_response`, `quota_exceeded`; `auth_failed` skips that provider. Each provider is tried at most once
  per call, and lines already translated are never sent again. The result has `provider`, `model`, `provider_id` and
  `attempts: [{provider, code}]` (`ok` for the one that answered). If all fail, the error keeps the last cause and carries `attempts` (in `details`).
- Economy: English lines go to the offline Argos model when it is installed (zero API calls); providers with a known lower price
  (your price or the provider's list) are tried first. Prices unknown = not claimed, nothing is assumed free. No translation cache is added here.
- Manual `api:<id>` never switches provider or model; the error is returned as before.
