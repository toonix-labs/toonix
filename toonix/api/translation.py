"""Translation API: online + offline (local neural) engines, model downloads, glossary.

  GET    /api/translate/languages
  POST   /api/translate                      {"texts": [...], "source": "auto", "target": "pt-BR",
                                              "engine": "online|argos|opus-light|opus-big", "context": true}
  GET    /api/translate/engines              engines + local models (installed, size, download progress)
  POST   /api/translate/models/{id}/install  start the download (the client shows the size first)
  DELETE /api/translate/models/{id}
  GET    /api/translate/glossary             [{"source", "target"}]
  PUT    /api/translate/glossary             {"entries": [...]}

The translation itself runs in a worker thread (run_in_threadpool), so the server and the editor
stay responsive; the offline engines are freed together with the other AI models when idle.
"""
from __future__ import annotations

import os
from pathlib import Path

import csv as _csv
import io
import json as _jsonlib

from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..core.local_mt import (ENGINE_MODELS, MODELS, Glossary, LocalMTError, LocalTranslator, ModelNotInstalled, ModelStore,
                             RuntimeMissing, runtime_available)
from ..core.providers import ProviderError
from ..core.translator import SOURCE_LANGUAGES, TARGET_LANGUAGES, TranslationError, Translator
from ..errors import InvalidOptionsError, JobNotFoundError, ToonixError

ENGINE_INFO = {
    "online": {"label": "Online (Google Translate)", "offline": False,
               "note": "Any language. Needs internet; only the text is sent."},
    "argos": {"label": "Argos Translate (offline)", "offline": True,
              "note": "English → Português (Brasil). Recommended offline engine."},
    "opus-light": {"label": "OPUS-MT light (offline)", "offline": True, "note": "English → Português (Brasil)."},
    "opus-big": {"label": "OPUS-MT big (offline)", "offline": True, "note": "English → Português (Brasil). Slower, more RAM."},
}


def _csv_cell(value: str) -> str:
    value = str(value or "")
    return f'"{value.replace(chr(34), chr(34) * 2)}"' if any(c in value for c in ',";\n') else value


def merge_glossary(existing: list[dict], incoming: list[dict]) -> tuple[list[dict], int, int]:
    """Add incoming terms whose source is new (case-insensitive). -> (entries, added, skipped)."""
    out = [dict(e) for e in existing]
    seen = {str(e["source"]).strip().lower() for e in out}
    added = skipped = 0
    for entry in incoming:
        key = str(entry["source"]).strip().lower()
        if key in seen:
            skipped += 1
            continue
        seen.add(key)
        out.append(entry)
        added += 1
    return out, added, skipped


def glossary_response(entries: list[dict], format: str, name: str) -> Response:
    if format == "csv":
        lines = ["source,target,note"] + [",".join(_csv_cell(e.get(k, "")) for k in ("source", "target", "note")) for e in entries]
        return Response("\ufeff" + "\n".join(lines), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename={name}.csv"})
    return Response(_jsonlib.dumps(entries, ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename={name}.json"})


def _xlsx_rows(data: bytes) -> list[list[str]]:
    """First worksheet of an .xlsx as rows of strings (stdlib zip + XML; no extra dependency)."""
    import re as _re
    import zipfile
    from xml.etree import ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(ns + "si"):
                shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
        sheets = sorted(n for n in z.namelist() if _re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        root = ET.fromstring(z.read(sheets[0]))
    except (zipfile.BadZipFile, KeyError, IndexError, ET.ParseError) as exc:
        raise ValueError("The XLSX file could not be read.") from exc
    rows = []
    for row in root.iter(ns + "row"):
        cells: dict[int, str] = {}
        for c in row.iter(ns + "c"):
            col = 0
            for ch in _re.match(r"[A-Z]+", c.get("r", "A")).group():
                col = col * 26 + ord(ch) - 64
            kind, v = c.get("t"), c.find(ns + "v")
            if kind == "s" and v is not None:
                value = shared[int(v.text)]
            elif kind == "inlineStr":
                value = "".join(t.text or "" for t in c.iter(ns + "t"))
            else:
                value = v.text if v is not None and v.text else ""
            cells[col - 1] = value
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows


def parse_glossary(data: bytes, filename: str = "") -> list[dict]:
    """CSV / TXT / JSON -> [{source, target, note}]. Format from the extension, then from content."""
    name = (filename or "").lower()
    if name.endswith(".xlsx") or data[:2] == b"PK":
        return _glossary_rows(_xlsx_rows(data))
    text = data.decode("utf-8-sig", errors="replace")
    stripped = text.lstrip()
    if name.endswith(".json") or stripped[:1] in "[{":
        try:
            doc = _jsonlib.loads(text)
        except ValueError as exc:
            raise ValueError("The JSON glossary file is not valid.") from exc
        rows = doc if isinstance(doc, list) else ([{"source": k, "target": v} for k, v in doc.items()] if isinstance(doc, dict) else [])
        out = []
        for row in rows:
            if isinstance(row, dict):
                out.append({"source": row.get("source") or row.get("term") or row.get("original") or "",
                            "target": row.get("target") or row.get("translation") or row.get("tradução") or "",
                            "note": row.get("note") or row.get("obs") or row.get("observação") or ""})
        return [e for e in out if str(e["source"]).strip()]
    # CSV / TXT: a header row with source/target is detected and skipped; separators = , ; tab =
    rows = []
    use_csv = name.endswith(".csv") or (not name.endswith(".txt") and "=" not in text and "\t" not in text)
    if use_csv:
        first = text.split("\n", 1)[0]
        reader = _csv.reader(io.StringIO(text), delimiter=";" if first.count(";") > first.count(",") else ",")   # Excel pt-BR uses ;
        cells = [r for r in reader if any(c.strip() for c in r)]
    else:
        cells = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            for sep in ("=", "\t", ";", "|", "->"):
                if sep in line:
                    cells.append([p.strip() for p in line.split(sep)])
                    break
            else:
                cells.append([line])
    return _glossary_rows(cells)


def _glossary_rows(cells: list[list[str]]) -> list[dict]:
    rows = []
    for i, cols in enumerate(cells):
        cols = [str(c or "").strip() for c in cols]
        if not cols or not cols[0]:
            continue
        if i == 0 and len(cols) >= 2 and cols[0].lower() in ("source", "term", "original", "termo") \
                and cols[1].lower() in ("target", "translation", "tradução", "traducao"):
            continue                                              # header row
        rows.append({"source": cols[0], "target": cols[1] if len(cols) > 1 else "",
                     "note": cols[2] if len(cols) > 2 else ""})
    if not rows:
        raise ValueError("No glossary terms were found in the file. Use CSV, TXT (source = target), JSON or XLSX.")
    return rows


class TranslationUnavailableError(ToonixError):
    status = 503
    code = "translation_unavailable"


class ModelNotInstalledError(ToonixError):
    status = 409
    code = "model_not_installed"


async def _json(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        body = None
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise InvalidOptionsError("Send a JSON object.")
    return body


def register_translation(app: FastAPI, settings: Settings, pipeline=None) -> Translator:
    models_dir = Path(os.environ.get("TOONIX_TRANSLATE_MODELS_DIR") or Path(settings.lama_model).parent / "translate")
    store = ModelStore(models_dir)
    app.state.translate_models = store        # also holds the OCR readers for Korean/Japanese/Chinese
    glossary = Glossary(Path(settings.data_dir) / "translate-glossary.json")
    local = LocalTranslator(store, glossary)
    register = getattr(pipeline, "register_model", None)
    if register:
        register(local)                 # idle release frees the loaded translation model too
    from ..core.providers import ProviderManager
    from .translate_providers import ProviderApiError, register_translate_providers
    external = ProviderManager(Path(settings.data_dir))
    translator = Translator(local=local, glossary=glossary, external=external)
    register_translate_providers(app, external, _json)

    def model_status(model_id: str) -> dict:
        return store.status(model_id)

    @app.get("/api/translate/languages")
    def languages():
        return {"source": SOURCE_LANGUAGES, "target": TARGET_LANGUAGES}

    @app.get("/api/translate/engines")
    def engines():
        ok, why = runtime_available()
        out = []
        for name, info in ENGINE_INFO.items():
            entry = {"id": name, **info}
            if name in ENGINE_MODELS:
                entry["model"] = model_status(ENGINE_MODELS[name])
                entry["ready"] = ok and entry["model"]["installed"]
            else:
                entry["ready"] = True
            out.append(entry)
        return {"engines": out, "runtime": {"available": ok, "message": why}, "models_dir": str(models_dir.resolve()),
                "ocr_models": [model_status(m) for m, spec in MODELS.items() if spec.engine == "ocr"],
                "glossary_terms": len(glossary.entries)}

    @app.post("/api/translate/models/{model_id}/install")
    def install(model_id: str):
        if model_id not in MODELS:
            raise JobNotFoundError(f"Unknown translation model: {model_id}")
        ok, why = runtime_available()
        if not ok and MODELS[model_id].engine != "ocr":       # OCR models run on ONNX Runtime, not CTranslate2
            raise TranslationUnavailableError(why)
        return {"model": store.install(model_id)}

    @app.delete("/api/translate/models/{model_id}")
    def remove(model_id: str):
        if model_id not in MODELS:
            raise JobNotFoundError(f"Unknown translation model: {model_id}")
        local.unload(model_id)
        reader = getattr(getattr(app.state, "regions", None), "reader", None)
        if reader is not None and MODELS[model_id].engine == "ocr":
            reader.release(model_id)
        store.remove(model_id)
        return {"model": model_status(model_id)}

    @app.get("/api/translate/glossary")
    def get_glossary():
        return {"entries": glossary.entries}

    @app.put("/api/translate/glossary")
    async def put_glossary(request: Request):
        body = await _json(request)
        try:
            return {"entries": glossary.replace_all(body.get("entries"))}
        except ValueError as exc:
            raise InvalidOptionsError(str(exc)) from exc

    @app.post("/api/translate/glossary/import")
    async def import_glossary(request: Request, filename: str = "", merge: bool = True):
        """Parse an uploaded glossary file (CSV/TXT/JSON), merge with (or replace) the current one,
        dedupe by source, and save. Returns {entries, added, skipped}."""
        data = await request.body()
        if not data:
            raise InvalidOptionsError("Send the glossary file in the request body.")
        if len(data) > 4 * 1024 * 1024:
            raise InvalidOptionsError("The glossary file is too large (max 4 MB).")
        try:
            incoming = parse_glossary(data, filename)
        except ValueError as exc:
            raise InvalidOptionsError(str(exc)) from exc
        existing, added, skipped = merge_glossary(glossary.entries if merge else [], incoming)
        try:
            saved = glossary.replace_all(existing)
        except ValueError as exc:
            raise InvalidOptionsError(str(exc)) from exc
        return {"entries": saved, "added": added, "skipped": skipped}

    @app.get("/api/translate/glossary/export")
    def export_glossary(format: str = "json"):
        return glossary_response(glossary.entries, format, "toonix-glossary")

    @app.post("/api/translate")
    async def translate(request: Request):
        body = await _json(request)
        engine = str(body.get("engine") or "online")
        try:
            return await run_in_threadpool(translator.translate, body.get("texts"),
                                           str(body.get("source") or "auto"), str(body.get("target") or "pt-BR"),
                                           engine, bool(body.get("context", True)))
        except ProviderError as exc:
            raise ProviderApiError(exc) from exc
        except ModelNotInstalled as exc:
            raise ModelNotInstalledError(str(exc), details={"engine": engine, "model": model_status(exc.spec.id)}) from exc
        except RuntimeMissing as exc:
            raise TranslationUnavailableError(str(exc)) from exc
        except ValueError as exc:
            raise InvalidOptionsError(str(exc)) from exc
        except (TranslationError, LocalMTError) as exc:
            raise TranslationUnavailableError(str(exc)) from exc

    app.state.translator = translator
    return translator
