# Onboarding: first run, recommended settings and the guided tutorial

What a new user sees the first time Toonix opens, and how it stays out of the way afterwards.

| Part | Where |
|------|-------|
| Progress, first-run detection, recommendation, pre-configuration | `toonix/api/onboarding.py` |
| Welcome, tutorial engine, "Learn to use Toonix" on the home screen | `client/modules/onboarding.js` |
| Tutorial text (pt-BR + English), steps, tracks | `client/modules/onboarding-content.js` |
| Tests | `tests/test_onboarding.py`, `tests/test_onboarding.mjs`, `tests/test_providers.py` (NVIDIA key state) |

## Behaviour

- **New installation** (the data folder has no trace of use: `MARKERS` in `onboarding.py`): the recommended settings
  are applied once, then the welcome shows **once**, with *Start tutorial* and *Not now*.
- **Not now** / **×** never disable the tutorial: the home screen keeps the section *Learn to use Toonix* (full
  tutorial, first project, AI translation, NVIDIA API, editing tools, export, restore recommended settings).
  No pop-up on later starts.
- **Existing installation** (updating from a version without onboarding): no welcome, no pre-configuration; the
  learning section is on the home screen.
- **Progress** is saved on the server at every step: status `not_started | skipped | in_progress | completed`, the
  topic (`track`) and the step. Closing Toonix during the tutorial, or updating it, resumes at the same step
  (*Continue where you left off*). A completed tutorial can run again (`completed_count`).
- The tutorial walks the **real interface**: each step opens its screen (workspace view or Settings category),
  highlights an element and shows a card beside it. The dimming and the ring take no click: the user can try
  things. When the element is not on screen (no chapter open yet, plugin not installed) the card shows in the
  centre with a note.

## Storage

`<data_dir>/onboarding.json`, written atomically, apart from `app-settings.json` and from the AI providers: the
tutorial state never holds a key or a provider setting, and the NVIDIA configuration lives only in the provider
system (keys in the OS secret store, see `docs/translation-providers.md`). The data folder survives updates. A
damaged file is treated as an existing installation (no pop-up, nothing applied).

## API

| Route | |
|-------|--|
| `GET /api/onboarding` | state + `show_welcome` |
| `POST /api/onboarding` | `{status?, step?, track?, welcome_seen?: true}` (validated; unknown fields refused) |
| `GET /api/onboarding/recommendation` | hardware (RAM, cores, CUDA, free disk), local models present, recommended values |
| `POST /api/onboarding/preconfig` | `{"mode": "first_run"}` once, only on a new installation, never over a saved setting; `{"mode": "restore"}` = the user's request (confirmation in the app). Blocked from phone access, like `/api/settings`. |

## Recommended settings

From `recommend()` (unknown hardware counts as a modest computer):

| Computer | Processing speed | Chapter cleaning | Free models when idle |
|----------|------------------|------------------|-----------------------|
| RAM < 6 GB or ≤ 2 logical cores (or unknown) | Eco | one page at a time | 2 min (RAM < 8 GB) |
| otherwise | Balanced | joined pages | 5 min |
| RAM ≥ 16 GB and ≥ 8 logical cores | Fast | joined pages | 5 min |

Always: Automatic interface mode, Argos offline translation (its model is downloaded only after the user confirms
the size), translate after OCR, RapidOCR, background extras off. Never: a paid or external service, an API key, a
download. The client part (browser settings, processing speed) is applied by `onboarding.js`: on `first_run` only
keys the user never set.

## Tutorial content

Six parts (getting to know Toonix, first project, automatic processing, editing and reviewing, saving and
exporting, more features) and an optional NVIDIA API part. Steps are data (`STEPS`); topics are lists of steps
(`TRACKS`). `tests/test_onboarding.mjs` fails when a step highlights an element that no longer exists in the
interface, so a UI change shows up in the tests.

**NVIDIA text** states only what the official pages said when checked (2026-11-30: the NIM API quickstart at
docs.api.nvidia.com and the NIM FAQ on the NVIDIA developer forums): *Get API Key* on a model page of
build.nvidia.com, e-mail then sign in or set a password, membership of the free NVIDIA Developer Program, free
access meant for prototyping/evaluation with limits shown in the account, production under an NVIDIA AI Enterprise
licence, *Acknowledge & Continue* for third-party models. It does not state a key prefix, a number for the limits or
a fixed page of keys (none was stated there; the test checks it). Re-check those pages before changing the text.

Test connection is the existing provider test (a real, tiny translation). Saving a key is never reported as a
working connection: without a model, NVIDIA's model list answers even for a wrong key, so the test says the key was
not checked yet (`key_not_checked`) instead of "key accepted".

## Not covered

- A valid NVIDIA key was not tested end to end in the automated tests (no key on the test machine); the invalid-key
  paths were tested against the real endpoint (401 with a model; `key_not_checked` without).
- Language: the tutorial follows Settings → Language (pt-BR or English) when the app starts.
