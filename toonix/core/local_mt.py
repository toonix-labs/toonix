"""Offline neural translation (English -> Brazilian Portuguese) with CTranslate2.

Engines (all CPU, int8, no CUDA/NVIDIA needed, Windows + Linux wheels):
  argos  Argos Translate en->pb 1.9 package (an OPUS-MT model packaged by Argos). The package is
         run directly with CTranslate2 + SentencePiece: the `argostranslate` pip package would pull
         stanza + PyTorch (hundreds of MB) only to split sentences, which is done here with a regex.
  opus   OPUS-MT / MarianMT converted to CTranslate2 int8:
           opus-en-romance   Helsinki-NLP/opus-mt-en-ROMANCE  (light)
           opus-tc-big-en-pt Helsinki-NLP/opus-mt-tc-big-en-pt (bigger, slower)

Models are downloaded only when the user asks (the size is shown first), verified by SHA-256 and
stored under models/translate/<id>/ for offline use. Nothing is installed automatically.

Quality steps around the model (measured, see docs/translation.md):
  * ALL-CAPS lettering is sent in sentence case (caps input breaks these models), result upper-cased.
  * Every line is split into sentences: Marian models drop sentences of multi-sentence input.
  * Glossary terms are substituted before translating; if the model mangles one, the sentence is
    translated again with an opaque placeholder that is swapped back afterwards.
  * Context: a sentence is translated together with the previous one and the decoder is forced to
    start with the previous translation (target_prefix), so pronouns/gender follow the neighbour
    ("Where is my sword?" "It's broken." -> "Está quebrada."). Only the new part is kept; if it looks
    wrong the plain translation is used.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("toonix.local_mt")

USER_AGENT = "Toonix/0.2 (local webtoon editor; model download)"
MAX_CONTEXT_CHARS = 200


@dataclass(frozen=True)
class ModelFile:
    name: str           # path inside the model folder (or the archive file name)
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class ModelSpec:
    id: str
    engine: str          # "argos" | "opus"
    label: str
    description: str
    source: str
    target: str
    files: tuple[ModelFile, ...]
    license: str
    homepage: str
    target_token: str | None = None      # OPUS multi-target models: >>pob<< / >>pt_br<<
    archive: bool = False                # Argos: one .argosmodel zip, extracted without stanza/
    disk_mb: int = 0
    # Context between nearby sentences (target-prefix decoding). Measured on the manga test set:
    # OPUS models keep quality and fix gender ("It's broken." -> "Está quebrada."); the Argos
    # model never fixed gender and lost ~3.5 chrF, so it translates sentence by sentence.
    context: bool = True

    @property
    def download_bytes(self) -> int:
        return sum(f.size for f in self.files)


_ARGOS = "https://argos-net.com/v1/"
_GOW = "https://huggingface.co/gow-solucoes/opus-mt-en-pt-ct2/resolve/884d2305736eb9c15e297bd2cb7fc95727283b32/"
_ROM = "https://huggingface.co/manancode/opus-mt-en-ROMANCE-ctranslate2-android/resolve/c2fd9734fc50aae0833ca3bae66d53b4caeebfde/"

MODELS: dict[str, ModelSpec] = {m.id: m for m in (
    ModelSpec(
        id="argos-en-pb", engine="argos", label="Argos Translate · English → Português (Brasil)",
        description="Recommended. Small and fast; best score in the Toonix manga test.",
        source="en", target="pt-BR", archive=True, disk_mb=79, context=False,
        files=(ModelFile("translate-en_pb-1_9.argosmodel", _ARGOS + "translate-en_pb-1_9.argosmodel", 66179201,
                         "1d1cd5e9540c6b38c258bed002a42d3b311b8a189acb74feaa311ef30d175c5b"),),
        license="CC-BY 4.0 (OPUS-MT, packaged by Argos Translate)", homepage="https://www.argosopentech.com/argospm/index/"),
    ModelSpec(
        id="opus-en-romance", engine="opus", label="OPUS-MT light · English → Romance (pt-BR)",
        description="MarianMT base model in CTranslate2 int8. Same speed as Argos, different style.",
        source="en", target="pt-BR", target_token=">>pt_br<<", disk_mb=79,
        files=(
            ModelFile("model.bin", _ROM + "model.bin", 79567635, "3a9e867591ef1b801028dd0692e29cd94a689b32738b5556be2e741e2d700211"),
            ModelFile("config.json", _ROM + "config.json", 223, "8f6496adfc930cbfecbe8281112197705c488fab47d34b4829b06d7f478909af"),
            ModelFile("shared_vocabulary.json", _ROM + "shared_vocabulary.json", 1143456, "b8878cc17df957b360ad7c7970ac34479cafb1e9bf03b3bb0c9f7de82ec674f5"),
            ModelFile("source.spm", _ROM + "source.spm", 779155, "b1f89e7b05828846baf19109a61029a36838f1c4f3defc218e6aee0ee2787864"),
            ModelFile("target.spm", _ROM + "target.spm", 799001, "5e54632fe5ce5ef4108a827daccc121b7cd4ea589fbb4bd856b8dd06086166b2"),
        ),
        license="Helsinki-NLP/opus-mt-en-ROMANCE (CC-BY 4.0), CTranslate2 int8 conversion",
        homepage="https://huggingface.co/Helsinki-NLP/opus-mt-en-ROMANCE"),
    ModelSpec(
        id="opus-tc-big-en-pt", engine="opus", label="OPUS-MT big · English → Português (Brasil)",
        description="Larger MarianMT model (tc-big) in CTranslate2 int8. About 2× slower and 3× the RAM.",
        source="en", target="pt-BR", target_token=">>pob<<", disk_mb=228,
        files=(
            ModelFile("model.bin", _GOW + "model.bin", 235625373, "5c2b607d9f0c00e935a00a497aa4c523225288697fbca57ddb7f9ee96fe80006"),
            ModelFile("config.json", _GOW + "config.json", 223, "8f6496adfc930cbfecbe8281112197705c488fab47d34b4829b06d7f478909af"),
            ModelFile("shared_vocabulary.json", _GOW + "shared_vocabulary.json", 1008431, "9dcef92228c074bd608459f25472da586e2d15ca1ff1af0956d17573d35b9d1b"),
            ModelFile("source.spm", _GOW + "source.spm", 802741, "7a7fcf812cf03a5785daa35d4932bbbe69e7e605c0fe56fce5a3f731d6c355aa"),
            ModelFile("target.spm", _GOW + "target.spm", 824855, "b3cf20ccd4e48a89882cfdba157c05fa1cd71a6b69517dfc80e3a34d387ea91f"),
        ),
        license="Helsinki-NLP/opus-mt-tc-big-en-pt (CC-BY 4.0), CTranslate2 int8 conversion",
        homepage="https://huggingface.co/Helsinki-NLP/opus-mt-tc-big-en-pt"),
)}

# Text readers (OCR) for Asian raws, used only when the source language is Korean/Japanese/Chinese
# (toonix/core/ocr.py). PaddleOCR models exported to ONNX by RapidOCR, same files and checksums as the
# rapidocr 3.10 model list. Installed with the same downloader as the translation models.
_RAPID = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/"
MODELS.update({m.id: m for m in (
    ModelSpec(
        id="ocr-korean", engine="ocr", label="OCR · Korean (PP-OCRv5 Korean)",
        description="Reads Korean (Hangul) balloons. Used only when the source language is Korean: "
                    "the standard OCR cannot read Hangul.",
        source="ko", target="", disk_mb=13,
        files=(ModelFile("korean_PP-OCRv5_rec_mobile.onnx", _RAPID + "PP-OCRv5/rec/korean_PP-OCRv5_rec_mobile.onnx",
                         13488748, "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b"),),
        license="Apache-2.0 (PaddleOCR, ONNX by RapidOCR)", homepage="https://github.com/RapidAI/RapidOCR"),
    ModelSpec(
        id="ocr-cjk", engine="ocr", label="OCR · Chinese / Japanese (PP-OCRv6 medium)",
        description="Larger reader for Chinese (simplified and traditional) and Japanese, vertical text included. "
                    "Used only when the source language is Chinese or Japanese.",
        source="zh-CN, zh-TW, ja", target="", disk_mb=74,
        files=(ModelFile("PP-OCRv6_rec_medium.onnx", _RAPID + "PP-OCRv6/rec/PP-OCRv6_rec_medium.onnx",
                         76629984, "eef444829dbbe18d7fea59a3f6eb75647518d2b3a9568d27c92e42940204894b"),),
        license="Apache-2.0 (PaddleOCR, ONNX by RapidOCR)", homepage="https://github.com/RapidAI/RapidOCR"),
)})

# Engine name used by the client -> model id.
ENGINE_MODELS = {"argos": "argos-en-pb", "opus-light": "opus-en-romance", "opus-big": "opus-tc-big-en-pt"}


class LocalMTError(Exception):
    code = "local_mt_error"


class RuntimeMissing(LocalMTError):
    code = "local_mt_runtime_missing"


class ModelNotInstalled(LocalMTError):
    code = "model_not_installed"

    def __init__(self, spec: ModelSpec) -> None:
        super().__init__(f"The model “{spec.label}” is not installed ({spec.download_bytes / 2**20:.0f} MB download).")
        self.spec = spec


def runtime_available() -> tuple[bool, str]:
    try:
        import ctranslate2  # noqa: F401
        import sentencepiece  # noqa: F401
    except ImportError as exc:
        return False, f"{exc.name} is not installed. Run setup_windows.bat (or pip install ctranslate2 sentencepiece)."
    return True, ""


# ---- text helpers ---------------------------------------------------------------------------------
_SENTENCE_END = re.compile(r"(?<=[.!?…])[\"'”’)\]]*\s+(?=[\"'“‘(\[¿¡]?[A-Z0-9À-Ý])")
_URL = re.compile(r"(https?://|www\.)\S+|\S+@\S+\.\w+", re.I)
_NON_LATIN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff\u0e00-\u0e7f]")


def split_sentences(text: str) -> list[str]:
    parts, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        parts.append(text[start:match.end()].strip())
        start = match.end()
    parts.append(text[start:].strip())
    return [p for p in parts if p]


def looks_english(text: str) -> bool:
    return not _NON_LATIN.search(text)


# ---- glossary --------------------------------------------------------------------------------------
class Glossary:
    """User terms: {"source": "Heavenly Demon", "target": "Demônio Celestial"}. Stored as JSON."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._entries: list[dict] = []
        self._compiled: list[tuple[re.Pattern, str]] = []
        self.version = 0
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = []
        self._set(data if isinstance(data, list) else [])

    def _set(self, entries: list) -> None:
        clean, seen = [], set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            source = re.sub(r"\s+", " ", str(entry.get("source") or "")).strip()[:120]
            target = re.sub(r"\s+", " ", str(entry.get("target") or "")).strip()[:120]
            note = re.sub(r"\s+", " ", str(entry.get("note") or "")).strip()[:200]
            if not source or source.lower() in seen:
                continue
            seen.add(source.lower())
            clean.append({"source": source, "target": target or source, "note": note})
        self._entries = clean
        ordered = sorted(clean, key=lambda e: -len(e["source"]))         # longest match first
        self._compiled = [(re.compile(r"(?<![\w])" + re.escape(e["source"]).replace(r"\ ", r"\s+") + r"(?![\w])", re.I), e["target"])
                          for e in ordered]
        self.version += 1

    @property
    def entries(self) -> list[dict]:
        return [dict(e) for e in self._entries]

    def merged(self, project_entries: list | None) -> "Glossary":
        """In-memory glossary: project terms first (they win on the same source), then global ones.
        Used per request, so a project's terms never leak into other projects."""
        if not project_entries:
            return self
        g = Glossary.__new__(Glossary)
        g.path, g._lock = None, threading.Lock()
        g._entries, g._compiled, g.version = [], [], 0
        g._set(list(project_entries) + self._entries)
        g.version = ("project", self.version, json.dumps(g._entries, ensure_ascii=False, sort_keys=True))
        return g

    def replace_all(self, entries: list) -> list[dict]:
        if not isinstance(entries, list) or len(entries) > 2000:
            raise ValueError("The glossary must be a list of at most 2000 terms.")
        with self._lock:
            self._set(entries)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._entries, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        return self.entries

    def apply(self, text: str, placeholders: bool = False) -> tuple[str, dict[str, str]]:
        """-> (text with terms replaced, {inserted string: final target})."""
        inserted: dict[str, str] = {}
        links = list(_URL.finditer(text))                    # links are never rewritten
        pieces = [(False, text[a:b]) for a, b in zip([0] + [m.end() for m in links], [m.start() for m in links] + [len(text)])]
        out = []
        for k, (_, piece) in enumerate(pieces):
            for i, (pattern, target) in enumerate(self._compiled):
                if pattern.search(piece):
                    token = f"TX{i}Q" if placeholders else target
                    piece = pattern.sub(token, piece)
                    inserted[token] = target
            out.append(piece)
            if k < len(links):
                out.append(links[k].group(0))
        return "".join(out), inserted


# ---- model store (download / verify / remove) ----------------------------------------------------
@dataclass
class Download:
    state: str = "idle"           # downloading | verifying | installing | done | error
    done: int = 0
    total: int = 0
    error: str = ""
    started: float = field(default_factory=time.time)


class ModelStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._downloads: dict[str, Download] = {}
        self._lock = threading.Lock()
        for leftover in self.root.glob(".tmp-*") if self.root.exists() else ():
            shutil.rmtree(leftover, ignore_errors=True)       # an interrupted download

    def folder(self, model_id: str) -> Path:
        return self.root / model_id

    def installed(self, model_id: str) -> bool:
        return (self.folder(model_id) / "toonix-model.json").is_file()

    def disk_bytes(self, model_id: str) -> int:
        folder = self.folder(model_id)
        return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) if folder.exists() else 0

    def downloads(self) -> dict[str, Download]:
        """Downloads of this run, finished or not (task list)."""
        with self._lock:
            return dict(self._downloads)

    def status(self, model_id: str) -> dict:
        spec = MODELS[model_id]
        job = self._downloads.get(model_id)
        busy = job is not None and job.state in {"downloading", "verifying", "installing"}
        return {
            "id": spec.id, "engine": spec.engine, "label": spec.label, "description": spec.description,
            "source": spec.source, "target": spec.target, "license": spec.license, "homepage": spec.homepage,
            "download_bytes": spec.download_bytes, "disk_mb": spec.disk_mb, "context": spec.context,
            "installed": self.installed(model_id) and not busy,
            "disk_bytes": self.disk_bytes(model_id) if self.installed(model_id) else 0,
            "download": None if job is None else {"state": job.state, "done": job.done, "total": job.total, "error": job.error},
        }

    def install(self, model_id: str) -> dict:
        spec = MODELS.get(model_id)
        if spec is None:
            raise KeyError(model_id)
        with self._lock:
            job = self._downloads.get(model_id)
            if job and job.state in {"downloading", "verifying", "installing"}:
                return self.status(model_id)
            self._downloads[model_id] = Download(state="downloading", total=spec.download_bytes)
        threading.Thread(target=self._install, args=(spec,), name=f"toonix-mt-dl-{model_id}", daemon=True).start()
        return self.status(model_id)

    def _install(self, spec: ModelSpec) -> None:
        job = self._downloads[spec.id]
        tmp = self.root / f".tmp-{spec.id}"
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            for item in spec.files:
                target = tmp / item.name
                start = job.done
                for attempt in range(4):
                    # Transient network errors (e.g. a CDN host that fails to resolve once) are retried:
                    # the file is downloaded again from the start, the checksum below is the final check.
                    digest = hashlib.sha256()
                    job.done = start
                    try:
                        request = urllib.request.Request(item.url, headers={"User-Agent": USER_AGENT})
                        with urllib.request.urlopen(request, timeout=60) as response, open(target, "wb") as out:
                            while chunk := response.read(1 << 20):
                                out.write(chunk)
                                digest.update(chunk)
                                job.done += len(chunk)
                        break
                    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                        if attempt == 3 or isinstance(exc, urllib.error.HTTPError) and exc.code < 500:
                            raise                                   # 404/403: retrying will not help
                        log.info("Model %s: %s, retrying (%d/3)", spec.id, exc, attempt + 1)
                        time.sleep(2 * (attempt + 1))
                job.state = "verifying"
                if target.stat().st_size != item.size or digest.hexdigest() != item.sha256:
                    raise LocalMTError(f"{item.name}: the download is damaged or was changed (checksum mismatch).")
                job.state = "downloading"
            job.state = "installing"
            if spec.archive:
                self._extract_argos(tmp / spec.files[0].name, tmp)
            (tmp / "toonix-model.json").write_text(json.dumps(
                {"id": spec.id, "engine": spec.engine, "installed_at": time.time(),
                 "files": {f.name: f.sha256 for f in spec.files}, "license": spec.license}, indent=1), encoding="utf-8")
            final = self.folder(spec.id)
            if final.exists():
                shutil.rmtree(final)
            os.replace(tmp, final)
            job.state = "done"
            log.info("Model %s installed (%.0f MB)", spec.id, self.disk_bytes(spec.id) / 2**20)
        except Exception as exc:              # network, disk, checksum: report, keep nothing half-done
            job.state = "error"
            job.error = (str(exc) if isinstance(exc, LocalMTError)
                         else "No connection to the download server." if isinstance(exc, (urllib.error.URLError, TimeoutError))
                         else f"{type(exc).__name__}: {exc}")
            log.warning("Model %s download failed: %s", spec.id, job.error)
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def _extract_argos(archive: Path, dest: Path) -> None:
        """Keep only what CTranslate2 needs: model/, sentencepiece.model, metadata, README (no stanza/)."""
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                parts = Path(info.filename).parts
                if len(parts) < 2 or info.is_dir() or ".." in parts:
                    continue
                inner = Path(*parts[1:])
                if inner.parts[0] not in {"model", "sentencepiece.model", "metadata.json", "README.md"}:
                    continue
                out = dest / inner
                out.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        archive.unlink()
        if not (dest / "model" / "model.bin").is_file() or not (dest / "sentencepiece.model").is_file():
            raise LocalMTError("The Argos package does not contain a CTranslate2 model.")

    def remove(self, model_id: str) -> None:
        if model_id not in MODELS:
            raise KeyError(model_id)
        shutil.rmtree(self.folder(model_id), ignore_errors=True)
        self._downloads.pop(model_id, None)


# ---- engine -------------------------------------------------------------------------------------------
class LocalEngine:
    """One loaded model. Thread-safe (one translation at a time); release() frees the RAM."""

    def __init__(self, spec: ModelSpec, folder: Path, threads: int | None = None) -> None:
        self.spec = spec
        self.folder = folder
        self.threads = threads or max(1, min(4, (os.cpu_count() or 2) // 2))   # leave CPU for the cleaner
        self._translator = None
        self._src = self._tgt = None
        self._lock = threading.RLock()
        self.last_used = 0.0

    @property
    def loaded(self) -> bool:
        return self._translator is not None

    def release(self) -> None:
        with self._lock:
            self._translator = self._src = self._tgt = None

    def _load(self) -> None:
        if self._translator is not None:
            return
        ok, why = runtime_available()
        if not ok:
            raise RuntimeMissing(why)
        import ctranslate2
        import sentencepiece as spm
        started = time.perf_counter()
        model_dir = self.folder / "model" if self.spec.engine == "argos" else self.folder
        last = None
        for compute in ("int8", "int8_float32", "float32"):
            try:
                self._translator = ctranslate2.Translator(str(model_dir), device="cpu", compute_type=compute,
                                                          inter_threads=1, intra_threads=self.threads)
                break
            except (ValueError, RuntimeError) as exc:
                last = exc
        if self._translator is None:
            raise LocalMTError(f"The model could not be loaded: {last}")
        if self.spec.engine == "argos":
            self._src = self._tgt = spm.SentencePieceProcessor(model_file=str(self.folder / "sentencepiece.model"))
        else:
            self._src = spm.SentencePieceProcessor(model_file=str(self.folder / "source.spm"))
            self._tgt = spm.SentencePieceProcessor(model_file=str(self.folder / "target.spm"))
        log.info("Translation model %s loaded in %.2fs (%d threads)", self.spec.id, time.perf_counter() - started, self.threads)

    def _encode(self, text: str) -> list[str]:
        tokens = self._src.encode(text, out_type=str)[:400]
        if self.spec.target_token:                              # OPUS: target-language token + </s>
            return [self.spec.target_token, *tokens, "</s>"]
        return tokens                                           # Argos config adds its own bos/eos

    def _decode(self, tokens: list[str]) -> str:
        if self.spec.engine == "argos":
            text = "".join(tokens).replace("▁", " ")
        else:
            text = self._tgt.decode(tokens)
        return re.sub(r"\s+", " ", text).strip()

    def translate(self, sentences: list[str], beam: int = 4) -> list[str]:
        if not sentences:
            return []
        with self._lock:
            self._load()
            self.last_used = time.monotonic()
            results = self._translator.translate_batch([self._encode(s) for s in sentences], beam_size=beam,
                                                       max_batch_size=32, max_decoding_length=256)
            return [self._decode(r.hypotheses[0]) for r in results]

    def translate_after(self, previous_source: str, previous_translation: str, sentence: str, beam: int = 4) -> str | None:
        """Translate `sentence` with the previous sentence as context; None when it fails."""
        with self._lock:
            self._load()
            self.last_used = time.monotonic()
            prefix = self._tgt.encode(previous_translation, out_type=str)
            if not prefix:
                return None
            result = self._translator.translate_batch(
                [self._encode(previous_source + " " + sentence)], target_prefix=[prefix], beam_size=beam,
                min_decoding_length=len(prefix) + 2, max_decoding_length=len(prefix) + 200)[0]
            tokens = result.hypotheses[0]
            if tokens[:len(prefix)] != prefix:
                return None
            return self._decode(tokens[len(prefix):])


# ---- the translator used by the API --------------------------------------------------------------------
def _letters_upper(text: str) -> bool:
    text = _URL.sub(" ", text)                               # links keep their own case
    cased = [c for c in text if c.isalpha() and c.lower() != c.upper()]
    return len(cased) >= 2 and all(c.isupper() for c in cased)


def _upper_keep_urls(text: str) -> str:
    parts, last = [], 0
    for match in _URL.finditer(text):
        parts += [text[last:match.start()].upper(), match.group(0)]
        last = match.end()
    return "".join(parts) + text[last:].upper()


def _sentence_case(text: str) -> str:
    lowered = text.lower()
    lowered = re.sub(r"(^|[.!?…]+[\"'”’)\]]*\s+)([\"'“‘(\[]?)([a-zà-ÿ])", lambda m: m.group(1) + m.group(2) + m.group(3).upper(), lowered)
    return re.sub(r"\bi\b", "I", lowered)                  # "i'm", "i will"


_BACK_REFERENCE = re.compile(r"\b(it|it's|its|she|she's|he|he's|her|him|they|they're|them|this|that|these|those|one)\b", re.I)


def needs_context(sentence: str) -> bool:
    """Context only helps short sentences that point back to the previous one (gender/number of
    "it", "she", "they"...). Measured: applying it to every sentence made unrelated lines worse."""
    words = re.findall(r"[\w']+", sentence)
    return 0 < len(words) <= 10 and bool(_BACK_REFERENCE.search(sentence))


def _plausible(candidate: str | None, plain: str) -> bool:
    if not candidate or not re.search(r"\w", candidate) or "⁇" in candidate:
        return False
    return 0.35 * len(plain) - 6 <= len(candidate) <= 2.5 * len(plain) + 12


class LocalTranslator:
    def __init__(self, store: ModelStore, glossary: Glossary) -> None:
        self.store = store
        self.glossary = glossary
        self._engines: dict[str, LocalEngine] = {}
        self._lock = threading.Lock()
        self._cache: dict[tuple, str] = {}

    # pipeline.register_model interface: idle release frees every loaded engine
    @property
    def loaded(self) -> bool:
        return any(e.loaded for e in self._engines.values())

    def release(self) -> None:
        for engine in self._engines.values():
            engine.release()

    def engine(self, model_id: str) -> LocalEngine:
        spec = MODELS[model_id]
        if not self.store.installed(model_id):
            raise ModelNotInstalled(spec)
        with self._lock:
            if model_id not in self._engines:
                self._engines[model_id] = LocalEngine(spec, self.store.folder(model_id))
            return self._engines[model_id]

    def unload(self, model_id: str) -> None:
        with self._lock:
            engine = self._engines.pop(model_id, None)
        if engine:
            engine.release()

    def translate(self, texts: list[str], model_id: str, *, context: bool = True,
                  glossary: Glossary | None = None) -> tuple[list[str | None], int]:
        """-> (translations aligned with texts, None for lines that are not English), failures."""
        engine = self.engine(model_id)
        gl = glossary or self.glossary
        units: list[tuple[int, str, bool, dict]] = []      # (text index, sentence sent to the model, caps, glossary)
        out: list[str | None] = [""] * len(texts)
        failures = 0
        for i, text in enumerate(texts):
            if not text:
                continue
            if not looks_english(text):
                out[i] = None
                failures += 1
                continue
            caps = _letters_upper(text)
            base = _sentence_case(text) if caps else text
            for sentence in split_sentences(base):
                prepared, inserted = gl.apply(sentence)
                units.append((i, prepared, caps, inserted))
        if not units:
            return out, failures

        key = (model_id, gl.version)
        plain = [self._cache.get((*key, u[1])) for u in units]
        missing = [k for k, value in enumerate(plain) if value is None]
        for k, value in zip(missing, engine.translate([units[k][1] for k in missing])):
            plain[k] = value
            self._cache[(*key, units[k][1])] = value

        final = list(plain)
        if context and engine.spec.context:
            for k in range(1, len(units)):
                prev_src, cur_src = units[k - 1][1], units[k][1]
                if len(prev_src) > MAX_CONTEXT_CHARS or not plain[k - 1] or not needs_context(cur_src):
                    continue
                cache_key = (*key, "ctx", prev_src, cur_src)
                if cache_key not in self._cache:
                    self._cache[cache_key] = engine.translate_after(prev_src, plain[k - 1], cur_src) or ""
                candidate = self._cache[cache_key]
                if _plausible(candidate, plain[k]) and all(t.lower() in candidate.lower() for t in units[k][3].values()):
                    final[k] = candidate

        # Glossary check: a term the model mangled -> translate that sentence with a placeholder.
        for k, (i, prepared, caps, inserted) in enumerate(units):
            if inserted and not all(t.lower() in final[k].lower() for t in inserted.values()):
                original = split_sentences(_sentence_case(texts[i]) if caps else texts[i])
                source = next((s for s in original if gl.apply(s)[0] == prepared), None)
                if source:
                    masked, tokens = gl.apply(source, placeholders=True)
                    retry = engine.translate([masked])[0]
                    for token, target in tokens.items():
                        retry = retry.replace(token, target)
                    final[k] = retry

        joined: dict[int, list[str]] = {}
        for (i, prepared, caps, _), text in zip(units, final):
            joined.setdefault(i, []).append(text.replace("⁇", "").strip())
        for i, parts in joined.items():
            result = " ".join(p for p in parts if p).strip()
            result = re.sub(r"^[-–]\s+", "", result) if not texts[i].lstrip().startswith(("-", "–")) else result
            out[i] = _upper_keep_urls(result) if _letters_upper(texts[i]) else result
        if len(self._cache) > 20000:
            self._cache.clear()
        return out, failures
