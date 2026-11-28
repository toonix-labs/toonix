# Translation engines (OCR → translation)

The Translation plugin reads every balloon with OCR and translates it right away
(Settings → Translation). Four engines:

| Engine | Runs | Languages | Download | RAM while translating |
|---|---|---|---|---|
| **Argos Translate** (default) | offline, CPU | English → Português (Brasil) | 63 MB | ~100 MB |
| OPUS-MT light (en-ROMANCE) | offline, CPU | English → Português (Brasil) | 78 MB | ~95 MB |
| OPUS-MT big (tc-big en-pt) | offline, CPU | English → Português (Brasil) | 227 MB | ~240 MB |
| Online (Google, MyMemory fallback) | internet | any → any | — | — |

Offline engines need no GPU, CUDA or account and no paid API. They run with
[CTranslate2](https://github.com/OpenNMT/CTranslate2) (int8) + SentencePiece, which are in
`requirements.txt` (~66 MB, wheels for Windows and Linux). The official `argostranslate` pip
package is **not** used: it pulls stanza + PyTorch (hundreds of MB) only to split sentences. The
Argos `.argosmodel` package is opened directly; its `stanza/` folder is not extracted.

## Models

- Nothing is downloaded automatically. The first time an offline engine is used, the OCR panel
  asks with the download size. Settings → *Translation · offline models* has Download / Remove / Test.
  After a "No", the panel does not ask again until you press **Translate page**.
- Files are pinned (URL + size + SHA-256) in `toonix/core/local_mt.py::MODELS`. A download goes to
  `models/translate/.tmp-<id>/` and is renamed into place only after every checksum matches.
- Stored in `models/translate/<id>/` (override: `TOONIX_TRANSLATE_MODELS_DIR`); works offline afterwards.
- Loaded models are freed with the other AI models after the idle time (Settings → Performance).

## Quality pipeline (`LocalTranslator.translate`)

1. ALL-CAPS lettering is sent in sentence case (caps input breaks these models: "YOU BRAT" → "Você brita");
   the result is upper-cased again. Links keep their case.
2. Every line is split into sentences, and all sentences of the page go in one batch. Marian models
   drop sentences from multi-sentence input ("Hurry up! We're running out of time!" lost "Hurry up!").
3. Glossary (Settings → *Translation · glossary*, `data/translate-glossary.json`): terms are swapped for
   their translation before translating (the model then fixes articles and gender, e.g. "A Líder da Seita
   está zangada"). If the model mangles one, that sentence is translated again with an opaque placeholder.
   Matching ignores case. Links are never rewritten. The glossary also applies to the Online engine.
4. Context (OPUS engines): a short sentence that points back ("it", "she", "they"…) is translated
   together with the previous sentence, with the decoder forced to start with the previous
   translation (`target_prefix`); only the new part is kept. "Where is my sword?" "It's broken." →
   "Está quebrad**a**". Applying context to every sentence made unrelated lines worse, and Argos lost
   quality with it, so Argos translates sentence by sentence.

## Measured (Ryzen 5 5600, CPU only, 4 threads)

25 manga/webtoon lines, references written by hand, chrF (higher is better):

| Engine | chrF | chrF, ALL-CAPS input | 25 lines | load |
|---|---|---|---|---|
| Argos en→pb | **79.1** | 76.3 | 0.41 s | 0.12 s |
| OPUS-MT light | 74.5 | 73.6 | 0.47 s | 0.15 s |
| OPUS-MT big | 77.0 | 77.1 | 0.89 s | 0.26 s |

Before sentence splitting, the Argos model scored 56.1 on the same set.
Context cases (gender after the previous line): OPUS light fixed 2 of 4, OPUS big 1 of 4, Argos 0 of 4.
Real chapter pages (OCR + offline translation): 1–2 s per page including OCR.

Limits: English source only (Korean/Japanese/Chinese lines are left untranslated with a message;
use Online for them). Very short exclamations are sometimes kept in English ("Hey!").

## API

`POST /api/translate` `{"texts", "source", "target", "engine": "online|argos|opus-light|opus-big", "context"}`.
409 `model_not_installed` carries the model and its size in `error.details.model`.
`GET /api/translate/engines`, `POST|DELETE /api/translate/models/{id}[/install]`,
`GET|PUT /api/translate/glossary`.

Licenses: OPUS-MT models are CC-BY 4.0 (Helsinki-NLP / University of Helsinki); the Argos package
is the OPUS-MT model packaged by Argos Translate. See `docs/model-licenses.md`.
