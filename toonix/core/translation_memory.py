"""Toonix Translation Memory: translations a human wrote or approved, reused on later lines and chapters.

Private: one JSON file in the data folder (data/translation-memory.json), never sent anywhere.
Separated per project (`project` = project id, None for chapters outside a project) and per target language.
Projects of the same series (projects.py) also reuse each other's lines; the line from the project itself wins.
Only human work is learned: a hand-edited translation or an accepted AI proposal. Plain AI output is not.
Matching is the whole line (spaces and case ignored), so a line is reused only where it was said the same way;
partial or fuzzy matches are not used (they are what produces wrong reuse).

Entry: {"id", "project", "target", "source", "translation", "approved", "origin": "manual"|"accepted",
        "created_at", "updated_at", "uses", "history": [{"translation", "at"}] (last 10)}
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

from .project_store import atomic_write_json, read_text_retry

HISTORY_MAX = 10
MAX_TEXT = 2000


WORD = re.compile(r"[^\W\d_]{3,}")                # words of 3+ letters, any script


def words(text: str) -> set[str]:
    return set(WORD.findall(str(text or "").casefold()))


def normalize(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


class TranslationMemory:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._entries: dict[str, dict] | None = None

    # ---- storage -----------------------------------------------------------------------------
    def _load(self) -> dict[str, dict]:
        if self._entries is None:
            # Only a missing file means "empty". Any other read error is raised and nothing is cached: an empty
            # cache would be saved over the real file on the next record() and every learned line would be lost.
            try:
                data = json.loads(read_text_retry(self.path))
            except FileNotFoundError:
                data = {}
            items = data.get("entries") if isinstance(data, dict) else None
            self._entries = {e["id"]: e for e in items or [] if isinstance(e, dict) and e.get("id")}
        return self._entries

    def _save(self) -> None:
        atomic_write_json(self.path, {"version": 1, "entries": list(self._entries.values())})

    @staticmethod
    def _key(project, target, source) -> tuple:
        return (project or None, str(target or "pt-BR"), normalize(source))

    def _find(self, project, target, source) -> dict | None:
        key = self._key(project, target, source)
        return next((e for e in self._load().values() if self._key(e["project"], e["target"], e["source"]) == key), None)

    # ---- learning ------------------------------------------------------------------------------
    def record(self, project, target, source: str, translation: str, origin: str = "manual", merge: bool = False) -> dict | None:
        """A human wrote or approved `translation` for `source`. merge: successive keystrokes of one edit
        replace the value without stacking history."""
        source, translation = str(source or "").strip(), str(translation or "").strip()
        if not normalize(source) or not translation or len(source) > MAX_TEXT or len(translation) > MAX_TEXT:
            return None                     # too long to reuse safely: never stored cut off
        now = time.time()
        with self._lock:
            entry = self._find(project, target, source)
            if entry is None:
                entry = {"id": uuid.uuid4().hex[:12], "project": project or None, "target": str(target or "pt-BR"),
                         "source": source, "translation": translation, "approved": True, "origin": origin,
                         "created_at": now, "updated_at": now, "uses": 0, "history": []}
                self._load()[entry["id"]] = entry
            elif entry["translation"] != translation:
                if not merge:
                    entry["history"].insert(0, {"translation": entry["translation"], "at": entry["updated_at"]})
                    del entry["history"][HISTORY_MAX:]
                entry.update(translation=translation, approved=True, origin=origin, updated_at=now)
            else:
                return entry
            self._save()
            return dict(entry)

    # ---- reuse --------------------------------------------------------------------------------
    def lookup(self, project, target, texts: list[str], related: list[str] = ()) -> list[str | None]:
        """Approved translation for each line, or None. `related`: other projects to look in (same series),
        in order of preference; the project's own line always wins."""
        with self._lock:
            rank = {p: i for i, p in enumerate([project or None, *[r for r in related if r and r != project]])}
            found = {}
            for e in self._load().values():
                where = rank.get(e["project"] or None)
                if e.get("approved") and where is not None and e["target"] == str(target or "pt-BR"):
                    key = normalize(e["source"])
                    if key not in found or where < found[key][0]:
                        found[key] = (where, e)
            found = {k: e for k, (_, e) in found.items()}
            out, used = [], False
            for text in texts:
                e = found.get(normalize(text)) if normalize(text) else None
                out.append(e["translation"] if e else None)
                if e:
                    e["uses"] = e.get("uses", 0) + 1
                    used = True
            if used:
                self._save()
            return out

    def examples(self, project, target, texts: list[str], related: list[str] = (), limit: int = 8,
                 max_chars: int = 1500) -> list[dict]:
        """Approved lines (project, then series) that share words with `texts`: shown to an AI translator as
        reference so names and terms stay the same. Lines identical to one of `texts` are left out (lookup reuses
        those as they are). Most shared words first; ties go to the project itself, then newer entries."""
        wanted = set().union(*(words(t) for t in texts)) if texts else set()
        same = {normalize(t) for t in texts}
        if not wanted:
            return []
        with self._lock:
            rank = {p: i for i, p in enumerate([project or None, *[r for r in related if r and r != project]])}
            scored = []
            for e in self._load().values():
                where = rank.get(e["project"] or None)
                if not e.get("approved") or where is None or e["target"] != str(target or "pt-BR")                         or normalize(e["source"]) in same:
                    continue
                shared = len(words(e["source"]) & wanted)
                if shared:
                    scored.append((-shared, where, -e.get("updated_at", 0), e))
        out, size, seen = [], 0, set()
        for *_, e in sorted(scored, key=lambda s: s[:3]):
            key = normalize(e["source"])
            size += len(e["source"]) + len(e["translation"])
            if key in seen or len(out) >= limit or size > max_chars:
                continue
            seen.add(key)
            out.append({"original": e["source"], "translation": e["translation"]})
        return out

    # ---- management (Settings / API) ----------------------------------------------------------
    def list(self, project=..., target: str | None = None, query: str | None = None, limit: int = 500) -> list[dict]:
        q = normalize(query) if query else ""
        with self._lock:
            items = [dict(e) for e in self._load().values()
                     if (project is ... or (e["project"] or None) == (project or None))
                     and (not target or e["target"] == target)
                     and (not q or q in normalize(e["source"]) or q in normalize(e["translation"]))]
        items.sort(key=lambda e: e["updated_at"], reverse=True)
        return items[:limit]

    def update(self, entry_id: str, *, translation: str | None = None, approved: bool | None = None) -> dict:
        with self._lock:
            entry = self._load().get(entry_id)
            if entry is None:
                raise KeyError(entry_id)
            if translation is not None:
                translation = str(translation).strip()
                if not translation:
                    raise ValueError("The translation cannot be empty; delete the entry instead.")
                if len(translation) > MAX_TEXT:
                    raise ValueError(f"The translation is longer than {MAX_TEXT} characters.")
                if translation != entry["translation"]:
                    entry["history"].insert(0, {"translation": entry["translation"], "at": entry["updated_at"]})
                    del entry["history"][HISTORY_MAX:]
                    entry.update(translation=translation, origin="manual")
            if approved is not None:
                entry["approved"] = bool(approved)
            entry["updated_at"] = time.time()
            self._save()
            return dict(entry)

    def delete(self, entry_id: str) -> bool:
        with self._lock:
            if self._load().pop(entry_id, None) is None:
                raise KeyError(entry_id)
            self._save()
            return True
