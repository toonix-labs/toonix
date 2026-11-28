"""Machine translation for OCR lines.

engine="online" (no API key) — providers, tried in order until one works:
  google     translate.googleapis.com "gtx" web endpoint: detects the source language
  mymemory   api.mymemory.translated.net (free tier, ~5000 chars/day per IP)

Only the text of the balloons is sent (never images). Results are cached in memory, so repeating a
page or re-opening the panel costs nothing. Any network/service problem raises TranslationError;
the caller keeps the OCR text so the user can retry.

engine="argos" | "opus-light" | "opus-big" — offline, see local_mt.py (English -> pt-BR only).
The user glossary (local_mt.Glossary) is applied for every engine.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("toonix.translate")

TIMEOUT = 12
MAX_TEXTS = 200
MAX_CHARS = 2000
USER_AGENT = "Mozilla/5.0 (Toonix local webtoon editor)"

SOURCE_LANGUAGES = {
    "auto": "Detect automatically", "en": "English", "ja": "Japanese", "ko": "Korean", "zh-CN": "Chinese (simplified)",
    "zh-TW": "Chinese (traditional)", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
    "id": "Indonesian", "ru": "Russian", "pt": "Portuguese", "th": "Thai", "vi": "Vietnamese",
}
TARGET_LANGUAGES = {
    "pt-BR": "Português (Brasil)", "en": "English", "es": "Español", "fr": "Français", "de": "Deutsch",
    "it": "Italiano", "id": "Bahasa Indonesia", "ru": "Русский", "ja": "日本語", "ko": "한국어", "zh-CN": "中文",
}
LANGUAGE_NAMES = {**TARGET_LANGUAGES, **SOURCE_LANGUAGES, "pt-BR": "Portuguese (Brazil)"}


class NotEnglishError(Exception):
    """Raised by an offline engine when nothing in the request is English."""


class TranslationError(Exception):
    """The translation service could not be reached or refused the request."""


def _google_code(lang: str) -> str:
    return {"pt-BR": "pt", "pt-PT": "pt"}.get(lang, lang)


def _http_json(url: str, data: bytes | None = None, headers: dict | None = None):
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise TranslationError(f"The translation service answered {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TranslationError("No connection to the translation service. Check the internet and try again.") from exc
    except ValueError as exc:
        raise TranslationError("The translation service sent an invalid answer.") from exc


def _google(text: str, source: str, target: str) -> tuple[str, str]:
    query = urllib.parse.urlencode({"client": "gtx", "sl": "auto" if source == "auto" else _google_code(source),
                                    "tl": _google_code(target), "dt": "t", "q": text})
    data = _http_json("https://translate.googleapis.com/translate_a/single?" + query)
    try:
        translated = "".join(part[0] for part in data[0] if part and part[0])
        detected = data[2] if isinstance(data[2], str) else source
    except (TypeError, IndexError) as exc:
        raise TranslationError("Unexpected answer from Google Translate.") from exc
    return translated, detected


def _mymemory(text: str, source: str, target: str) -> tuple[str, str]:
    pair = f"{'Autodetect' if source == 'auto' else source}|{target}"
    data = _http_json("https://api.mymemory.translated.net/get?" + urllib.parse.urlencode({"q": text, "langpair": pair}))
    if int(data.get("responseStatus") or 0) != 200:
        raise TranslationError(f"MyMemory: {data.get('responseDetails') or 'translation refused'}")
    detected = (data.get("responseData") or {}).get("detectedLanguage") or source
    return (data.get("responseData") or {}).get("translatedText") or "", str(detected).split("-")[0] if detected else source


PROVIDERS = {"google": _google, "mymemory": _mymemory}


_URL = re.compile(r"(https?://|www\.)\S+|\S+@\S+\.\w+", re.I)


def _letters_upper(text: str) -> bool:
    text = _URL.sub(" ", text)                               # links keep their own case
    cased = [c for c in text if c.isalpha() and c.lower() != c.upper()]     # CJK has no case
    return len(cased) >= 2 and all(c.isupper() for c in cased)


def _capitalize_caseless(source, translation):
    """Chinese/Japanese/Korean have no capital letters, and engines often answer in lower case ("oh?", "certo!").
    A balloon line starts with a capital: fix the first letter only, and only for such sources."""
    if not isinstance(translation, str) or not isinstance(source, str):
        return translation
    if any(c.isalpha() and c.lower() != c.upper() for c in _URL.sub(" ", source)):
        return translation                              # the source has case: keep what the engine chose
    return re.sub(r"^([^\w]*)(\w)", lambda m: m.group(1) + m.group(2).upper(), translation, count=1)


def _sentence_case(text: str) -> str:
    """Manga lettering is ALL CAPS; translators do better on normal case."""
    lowered = text.lower()
    return re.sub(r"(^|[.!?…]\s+)([a-zà-ÿ])", lambda m: m.group(1) + m.group(2).upper(), lowered)


ENGINES = ("online", "argos", "opus-light", "opus-big")

# A line translated into a Latin-script language that still has Chinese/Japanese/Korean characters was not
# translated (free engines often echo the source back). Never a valid result, never cached.
LATIN_TARGETS = ("pt-BR", "en", "es", "fr", "de", "it", "id")
CJK = re.compile("[぀-ヿ㐀-鿿가-힯豈-﫿]")


def not_in_target_script(value: str | None, target: str | None) -> bool:
    return (target or "pt-BR") in LATIN_TARGETS and bool(CJK.search(value or ""))


class Translator:
    def __init__(self, providers: tuple[str, ...] = ("google", "mymemory"), local=None, glossary=None,
                 external=None) -> None:
        self.providers = providers
        self.external = external        # providers.ProviderManager: the user's own API keys (engine "api[:id]")
        self.local = local              # local_mt.LocalTranslator (offline engines)
        self.glossary = glossary        # local_mt.Glossary
        self._cache: OrderedDict[tuple[str, str, str], tuple[str, str, str]] = OrderedDict()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="toonix-mt")

    def _one(self, text: str, source: str, target: str, glossary=None) -> tuple[str, str, str]:
        glossary = glossary or self.glossary
        key = (text, source, target, getattr(glossary, "version", None))
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        caps = _letters_upper(text)
        query = _sentence_case(text) if caps else text
        if glossary is not None:
            query, _ = glossary.apply(query)
        errors = []
        for name in self.providers:
            try:
                translated, detected = PROVIDERS[name](query, source, target)
            except TranslationError as exc:
                errors.append(f"{name}: {exc}")
                continue
            translated = translated.strip()
            if not_in_target_script(translated, target):    # an echo of the source: the next engine may do it
                errors.append(f"{name}: the engine answered in the original alphabet (not translated)")
                continue
            if caps:
                from .local_mt import _upper_keep_urls
                translated = _upper_keep_urls(translated)
            result = (translated, detected or source, name)
            with self._lock:
                self._cache[key] = result
                while len(self._cache) > 5000:
                    self._cache.popitem(last=False)
            return result
        raise TranslationError(errors[-1].split(": ", 1)[-1] if errors else "No translation service available.")

    def translate(self, texts: list[str], *args, **kwargs) -> dict:
        result = self._translate(texts, *args, **kwargs)
        if isinstance(result.get("translations"), list) and len(result["translations"]) == len(texts):
            result["translations"] = [_capitalize_caseless(src, out) for src, out in zip(texts, result["translations"])]
        return result

    def _translate(self, texts: list[str], source: str = "auto", target: str = "pt-BR", engine: str = "online",
                   context: bool = True, project_glossary: list | None = None, context_pairs=None, cancel=None,
                   model: str | None = None, tag: str | None = None, revision: dict | None = None,
                   examples: list | None = None) -> dict:
        """project_glossary: the chapter's own terms; they win over the global glossary.
        engine "api" / "api:<provider>": the user's own API key (context_pairs = earlier lines of the chapter;
        examples = lines a human approved in the project/series, shown to the model as reference)."""
        is_api = engine == "api" or engine.startswith("api:")
        if engine not in ENGINES and not is_api:
            raise ValueError(f"Unknown translation engine: {engine}")
        glossary = self.glossary.merged(project_glossary) if self.glossary is not None else None
        if is_api:
            if self.external is None:
                raise TranslationError("External translation providers are not available on this server.")
            if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts) or len(texts) > 500:
                raise ValueError("texts must be a list of at most 500 strings")
            if source not in SOURCE_LANGUAGES or target not in TARGET_LANGUAGES:
                raise ValueError(f"Unknown language: {source} -> {target}")
            args = dict(glossary=glossary, context_pairs=context_pairs if context else None, cancel=cancel, model=model, tag=tag)
            if revision:                                  # user instruction (+ current translations): API engines only
                args["revision"] = revision
            if examples:
                args["examples"] = examples
            texts = [t[:MAX_CHARS] for t in texts]
            if engine == "api:auto" and self.external.router_mode() == "economy":
                return self._economy(texts, source, target, context, glossary, args)
            return self.external.translate(engine, texts, source, target, **args)
        if engine != "online" and target == "pt-BR" and source not in ("auto", "en") and self.local is not None:
            # Mixed chapter (Korean/Japanese/Chinese raw with some English balloons): the English balloons go to
            # the OFFLINE engine (no internet needed, same quality), the others to the online engine.
            from .local_mt import looks_english
            english = [i for i, t in enumerate(texts) if t and looks_english(t)]
            if english and len(english) < len([t for t in texts if t]):
                others = [i for i, t in enumerate(texts) if t and i not in set(english)]
                local_part = self._translate_local([texts[i] for i in english], "en", target, engine, context, glossary)
                try:
                    online_part = self._translate_online([texts[i] for i in others], source, target, glossary)
                except TranslationError as exc:          # online down: keep the offline lines, report why
                    online_part = {"translations": [None] * len(others), "failed": len(others), "provider": "",
                                   "warning": f"{len(others)} line(s) not translated by the online engine: {exc}"}
                out = [None if t else "" for t in texts]
                for i, value in zip(english, local_part["translations"]):
                    out[i] = value
                for i, value in zip(others, online_part["translations"]):
                    out[i] = value
                failed = local_part["failed"] + online_part["failed"]
                return {**online_part, "translations": out, "failed": failed, "engine": engine,
                        "provider": f"{engine} (offline) + {online_part.get('provider') or 'online'}",
                        "warning": online_part.get("warning")}
        if engine != "online" and (target != "pt-BR" or source not in ("auto", "en")):
            # Offline models only do English -> pt-BR. A different target/source used to fail with a
            # 422 and leave the OLD translation on the page; use the online engine and say so.
            log.info("Offline engine %s cannot do %s -> %s, using the online engine", engine, source, target)
            result = self._translate_online(texts, source, target, glossary)
            result["fallback"] = engine
            return result
        if engine != "online":
            try:
                result = self._translate_local(texts, source, target, engine, context, glossary)
                if result["failed"] and source == "auto":
                    result = self._retry_failed_online(texts, result, target, glossary, engine)
                return result
            except NotEnglishError:
                # Offline models are English-only. Korean/Japanese/Chinese chapters go to the online
                # engine automatically instead of failing (the result says which engine was used).
                log.info("Offline engine %s: text is not English, using the online engine", engine)
                result = self._translate_online(texts, "auto", target, glossary)
                result["fallback"] = engine
                return result
        return self._translate_online(texts, source, target, glossary)

    def _economy(self, texts, source, target, context, glossary, args) -> dict:
        """Economy router: English lines go to the offline Argos model when it is installed (no API call); the rest,
        and any line Argos could not do, go to the router."""
        from .local_mt import ENGINE_MODELS, looks_english, runtime_available
        from .providers import ProviderError
        if (args.get("revision") or target != "pt-BR" or source not in ("auto", "en") or self.local is None or not runtime_available()[0]
                or not self.local.store.installed(ENGINE_MODELS["argos"])):
            return self.external.translate("api:auto", texts, source, target, **args)
        english = [i for i, t in enumerate(texts) if t.strip() and looks_english(t)]
        out = [None if t.strip() else "" for t in texts]
        try:
            for i, value in zip(english, self._translate_local([texts[i] for i in english], "en", target, "argos",
                                                               context, glossary)["translations"]):
                out[i] = value
        except (NotEnglishError, TranslationError):
            pass                                          # nothing usable offline: everything goes to the router
        rest = [i for i, v in enumerate(out) if v is None]
        if not rest:
            return {"translations": out, "detected": "en", "detected_name": "English", "target": target, "failed": 0,
                    "provider": "argos (offline)", "provider_id": "", "engine": "api:auto", "model": None, "usage": {},
                    "attempts": [], "pending": [], "cancelled": False, "warning": None, "error_code": None}
        offline = len(texts) - len(rest) - out.count("")
        try:
            res = self.external.translate("api:auto", [texts[i] for i in rest], source, target, **args)
        except ProviderError as exc:
            if not offline:
                raise
            return {"translations": out, "detected": "en", "detected_name": "English", "target": target, "failed": 0,   # keep Argos' lines
                    "provider": "argos (offline)", "provider_id": "", "engine": "api:auto", "model": None, "usage": {},
                    "attempts": exc.attempts, "pending": rest, "cancelled": False, "warning": exc.message,
                    "error_code": exc.code}
        for i, value in zip(rest, res["translations"]):
            out[i] = value
        res["pending"] = [rest[j] for j in res.get("pending", [])]
        if offline:
            res["provider"] = f"argos (offline) + {res['provider']}"
        return {**res, "translations": out}

    def _translate_online(self, texts: list[str], source: str, target: str, glossary=None) -> dict:
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            raise ValueError("texts must be a list of strings")
        if len(texts) > MAX_TEXTS:
            raise ValueError(f"At most {MAX_TEXTS} texts per request.")
        if source not in SOURCE_LANGUAGES:
            raise ValueError(f"Unknown source language: {source}")
        if target not in TARGET_LANGUAGES:
            raise ValueError(f"Unknown target language: {target}")
        cleaned = [re.sub(r"\s+", " ", t).strip()[:MAX_CHARS] for t in texts]
        jobs = {i: self._pool.submit(self._one, t, source, target, glossary) for i, t in enumerate(cleaned) if t}
        out, detected, providers, failures = [""] * len(cleaned), {}, set(), 0
        last_error = None
        for i, job in jobs.items():
            try:
                out[i], lang, provider = job.result()
                detected[lang] = detected.get(lang, 0) + 1
                providers.add(provider)
            except TranslationError as exc:
                failures += 1
                last_error = exc
                out[i] = None
        if jobs and failures == len(jobs):
            raise last_error or TranslationError("Translation failed.")
        language = max(detected, key=detected.get) if detected else (None if source == "auto" else source)
        # the real reason of a failed line (network, rate limit...) is shown to the user, not a guess
        warning = f"{failures} line(s) not translated by the online engine: {last_error}" if failures and last_error else None
        return {"translations": out, "detected": language, "detected_name": LANGUAGE_NAMES.get(language or "", language),
                "target": target, "provider": ", ".join(sorted(providers)), "failed": failures, "engine": "online",
                "warning": warning}

    def _retry_failed_online(self, texts, result: dict, target: str, glossary, engine: str) -> dict:
        """Offline lines that got no translation (e.g. not English) go to the online engine; if that fails too,
        the offline lines stay and the warning says why."""
        idx = [i for i, v in enumerate(result["translations"]) if v is None and texts[i].strip()]
        try:
            online = self._translate_online([texts[i] for i in idx], "auto", target, glossary)
        except TranslationError as exc:
            return {**result, "warning": f"{result.get('warning') or ''} Online engine: {exc}".strip()}
        out = list(result["translations"])
        for i, value in zip(idx, online["translations"]):
            out[i] = value
        return {**result, "translations": out, "failed": online["failed"], "fallback": engine,
                "provider": f"{engine} (offline) + {online.get('provider') or 'online'}", "warning": online.get("warning")}

    def _translate_local(self, texts, source: str, target: str, engine: str, context: bool, glossary=None) -> dict:
        from .local_mt import ENGINE_MODELS, looks_english
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            raise ValueError("texts must be a list of strings")
        if len(texts) > MAX_TEXTS:
            raise ValueError(f"At most {MAX_TEXTS} texts per request.")
        if source not in ("auto", "en"):
            raise ValueError("The offline engines translate from English only. Pick Online in Settings → Translation "
                             "for other source languages.")
        if target != "pt-BR":
            raise ValueError("The offline engines translate to Portuguese (Brazil) only. Pick Online for other languages.")
        if self.local is None:
            raise TranslationError("Offline translation is not available on this server.")
        cleaned = [re.sub(r"\s+", " ", t).strip()[:MAX_CHARS] for t in texts]
        translations, failures = self.local.translate(cleaned, ENGINE_MODELS[engine], context=context, glossary=glossary)
        if failures and failures == sum(1 for t in cleaned if t):
            raise NotEnglishError("This text is not English. The offline model translates English → Portuguese only; "
                                  "pick Online in Settings → Translation for Korean, Japanese or Chinese.")
        warning = None
        if failures:       # real cause: lines the offline model cannot read vs. lines it returned empty
            bad = sum(1 for t, v in zip(cleaned, translations) if t and v is None and not looks_english(t))
            warning = (f"{bad} line(s) do not look English for the offline engine (it translates English only)" if bad
                       else f"{failures} line(s) got no result from the offline engine")
        return {"translations": translations, "detected": "en", "detected_name": "English", "target": target,
                "provider": f"{engine} (offline)", "failed": failures, "engine": engine, "warning": warning}
