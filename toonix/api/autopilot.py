"""Toonix AutoPilot: one action letters a whole chapter on the server, no browser tab needed.

Per page, in order:  translate (reads the text first when needed) -> clean -> place -> letter
Every step reuses the existing services (RegionService.translate / clean / place_regions / apply_typeset).

State: <batch>/scan/autopilot.json (saved with projects and .wcu, like the rest of scan/):
  {"status": idle|running|done|cancelled|interrupted, "options": {...}, "started_at", "finished_at",
   "pages": {"<n>": {"translate": state, "clean": state, "place": state, "letter": state,
                     "error"?: str, "warnings"?: [str], "reviewed"?: true}}, "summary"?: {...}}
  step state: pending | running | done | warning | failed | skipped
A page that fails stops only that page; the rest of the chapter goes on. Starting again resumes:
steps already done are not repeated (pass "restart": true to redo everything).

Routes:
  POST /api/batches/{id}/autopilot          {"engine", "source", "target", "restart"?}   start / resume
  GET  /api/batches/{id}/autopilot          state (status "interrupted" if the server stopped mid-run)
  POST /api/batches/{id}/autopilot/cancel
  POST /api/batches/{id}/autopilot/review   {"page", "reviewed"}   a human checked the page: it leaves "to_review"
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from ..core.project_store import atomic_write_json, read_text_retry
from ..errors import InvalidOptionsError, JobNotReadyError, ToonixError
from .batches import BatchStatus

log = logging.getLogger("toonix.autopilot")

STEPS = ("translate", "clean", "place", "letter")
FINISHED = ("done", "warning", "skipped")
# same list as the plugin's chapter queue (regions-panel.js STOP_CODES): every other page would fail too
STOP_CODES = ("auth_failed", "quota_exceeded", "provider_not_configured", "model_not_found", "model_unavailable_for_account",
              "model_not_installed", "empty_response", "provider_bad_response")


def overlapping(boxes: list, share: float = 0.2) -> int:
    """How many text boxes cover another one by more than `share` of the smaller box (their letters would collide)."""
    rects = [tuple(float(b[k]) for k in ("x", "y", "w", "h")) for b in boxes
             if isinstance(b, dict) and str(b.get("text") or "").strip()
             and all(isinstance(b.get(k), (int, float)) for k in ("x", "y", "w", "h"))]
    hit = set()
    for i, (x, y, w, h) in enumerate(rects):
        for j in range(i + 1, len(rects)):
            ox, oy, ow, oh = rects[j]
            ix, iy = min(x + w, ox + ow) - max(x, ox), min(y + h, oy + oh) - max(y, oy)
            if ix > 0 and iy > 0 and ix * iy > share * min(w * h, ow * oh):
                hit |= {i, j}
    return len(hit)


class ProviderStopped(InvalidOptionsError):
    """The provider refused for a reason every other page would hit too: the whole run stops."""


class AutoPilot:
    def __init__(self, regions) -> None:
        self.regions = regions
        self.batches = regions.batches
        self._threads: dict[str, threading.Thread] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._guard = threading.Lock()
        # Windows: os.replace fails while another thread has the file open, so reads and writes never overlap
        self._io = threading.Lock()

    def path(self, batch_id: str) -> Path:
        return self.batches.get(batch_id).dir / "scan" / "autopilot.json"

    def _load(self, batch_id: str) -> dict:
        import json
        # Only a missing file means "never run": a file locked for a moment (antivirus) must not reset the
        # run, or start() would redo every finished step (and repeat paid translation calls).
        try:
            with self._io:
                state = json.loads(read_text_retry(self.path(batch_id)))
        except FileNotFoundError:
            state = None
        except ValueError:
            log.warning("AutoPilot state of %s is unreadable; starting over", batch_id)
            state = None
        return state if isinstance(state, dict) and isinstance(state.get("pages"), dict) else {"status": "idle", "pages": {}}

    def _save(self, batch_id: str, state: dict) -> None:
        state["updated_at"] = time.time()
        with self._io:
            atomic_write_json(self.path(batch_id), state)

    def running(self, batch_id: str) -> bool:
        thread = self._threads.get(batch_id)
        return bool(thread and thread.is_alive())

    def active(self) -> list[str]:
        """Chapters with an AutoPilot run alive right now (task list)."""
        return [batch_id for batch_id, thread in list(self._threads.items()) if thread.is_alive()]

    def status(self, batch_id: str) -> dict:
        state = self._load(batch_id)
        if state.get("status") == "running" and not self.running(batch_id):
            state["status"] = "interrupted"            # the server stopped mid-run: start again to resume
        pages = state["pages"].values()
        state["progress"] = {
            "pages": len(state["pages"]),
            "done": sum(all(p.get(s) in FINISHED for s in STEPS) for p in pages),
            "failed": sum(any(p.get(s) == "failed" for s in STEPS) for p in pages),
            "warnings": sum(any(p.get(s) == "warning" for s in STEPS) for p in pages),
        }
        if state["pages"] and state["status"] != "running":
            state["inspection"] = self.inspect(batch_id, state)
        return state

    def inspect(self, batch_id: str, state: dict | None = None) -> dict:
        """Page Inspector: what needs a human, by priority, so nobody has to check every page.
        critical  a step failed (the original text may still be there, or no translation was applied)
        attention lines without translation or with doubtful OCR
        warning   lettering that needs a look (text too big for its box, boxes on top of each other, font not
                  available, edited regions)
        approved  nothing found
        A page a human marked "reviewed" keeps its level and issues but leaves "to_review"."""
        state = state or self._load(batch_id)
        report = {p["page"]: p for p in self.regions.summary(batch_id, (state.get("options") or {}).get("target"))["pages"]}
        pages = []
        for key in sorted(state["pages"], key=int):
            run, number, issues = state["pages"][key], int(key), {"critical": [], "attention": [], "warning": []}
            if run.get("error"):
                issues["critical"].append(run["error"])
            info = report.get(number) or {}
            for flag in info.get("flags") or []:
                if flag in ("no regions found", "not scanned"):
                    continue                                        # a page without text is fine
                issues["warning" if flag.startswith("edited") else "attention"].append(flag)
            notes = run.get("warnings") or {}
            for note in (notes if isinstance(notes, list) else [n for step in STEPS for n in notes.get(step, [])]):
                if "not translated" in note:
                    continue                                        # already counted from the regions ("translation(s) failed")
                issues["warning"].append(note)
            level = next((k for k in ("critical", "attention", "warning") if issues[k]), "approved")
            pages.append({"page": number, "level": level, "issues": [i for k in ("critical", "attention", "warning") for i in issues[k]]})
            if run.get("reviewed") and level != "approved":
                pages[-1]["reviewed"] = True
        counts = {k: sum(p["level"] == k for p in pages) for k in ("critical", "attention", "warning", "approved")}
        counts["reviewed"] = sum(bool(p.get("reviewed")) for p in pages)
        return {"pages": pages, "counts": counts,
                "to_review": [p["page"] for p in pages if p["level"] != "approved" and not p.get("reviewed")]}

    def review(self, batch_id: str, body: dict) -> dict:
        """A human checked a page (or takes the mark back). Refused while the run is writing the same file."""
        self.batches.get(batch_id)
        try:
            key = str(int(body.get("page")))
        except (TypeError, ValueError):
            raise InvalidOptionsError("Send the page number.") from None
        with self._guard:
            if self.running(batch_id):
                raise JobNotReadyError("AutoPilot is still running on this chapter; review when it finishes.")
            state = self._load(batch_id)
            if key not in state["pages"]:
                raise InvalidOptionsError(f"Page {key} has no AutoPilot result.")
            if body.get("reviewed", True):
                state["pages"][key]["reviewed"] = True
            else:
                state["pages"][key].pop("reviewed", None)
            self._save(batch_id, state)
        return self.status(batch_id)

    def start(self, batch_id: str, body: dict) -> dict:
        batch = self.batches.get(batch_id)
        if batch.status not in (BatchStatus.done,):
            raise JobNotReadyError("The chapter is still being prepared; start AutoPilot when it is ready.")
        engine = str(body.get("engine") or "")
        if not engine:
            raise InvalidOptionsError("Choose a translation engine.")
        with self._guard:
            if self.running(batch_id):
                raise JobNotReadyError("AutoPilot is already running on this chapter.")
            old = self._load(batch_id)
            options = {"engine": engine, "source": str(body.get("source") or "auto"),
                       "target": str(body.get("target") or "pt-BR"), "context": bool(body.get("context", True))}
            if old.get("options") and old["options"] != options:
                body = {**body, "restart": True}       # other language/engine: earlier results do not count
            pages = {} if body.get("restart") else old["pages"]
            for n in range(1, len(batch.outputs) + 1):
                page = pages.setdefault(str(n), {})
                for step in STEPS:
                    if page.get(step) not in FINISHED:
                        page[step] = "pending"
                        page.pop("reviewed", None)      # the page runs again: a new result needs a new look
                page.pop("error", None)
            state = {"status": "running", "error": None, "options": options, "started_at": time.time(), "finished_at": None,
                     "pages": pages}
            self._save(batch_id, state)
            cancel = self._cancel[batch_id] = threading.Event()
            thread = threading.Thread(target=self._run, args=(batch_id, state, cancel), daemon=True,
                                      name=f"autopilot-{batch_id}")
            self._threads[batch_id] = thread
            thread.start()
        return self.status(batch_id)

    def cancel(self, batch_id: str) -> dict:
        self.batches.get(batch_id)
        event = self._cancel.get(batch_id)
        if event is not None:
            event.set()
            self.regions.cancel_translation(batch_id)   # stops a provider call in flight
        return {"cancelled": event is not None}

    # ---- the run ---------------------------------------------------------------------------------
    def _run(self, batch_id: str, state: dict, cancel: threading.Event) -> None:
        try:
            for key in sorted(state["pages"], key=int):
                if cancel.is_set():
                    break
                self._page(batch_id, int(key), state["pages"][key], state["options"], cancel, state)
            state["status"] = "cancelled" if cancel.is_set() else "done"
            try:
                state["summary"] = {k: v for k, v in self.regions.summary(batch_id, state["options"]["target"]).items()
                                    if k in ("flagged", "total")}
            except ToonixError:
                pass
        except Exception:                                   # never leave the state "running" forever
            log.exception("AutoPilot crashed on %s", batch_id)
            state["status"] = "interrupted"
        state["finished_at"] = time.time()
        self._save(batch_id, state)

    def _page(self, batch_id: str, number: int, page: dict, options: dict, cancel: threading.Event, state: dict) -> None:
        if not isinstance(page.get("warnings"), dict):
            page["warnings"] = {}                           # per step: a resumed run keeps the warnings of finished steps
        for step in STEPS:
            if page.get(step) in FINISHED:
                continue
            if cancel.is_set():
                return
            page[step] = "running"
            self._save(batch_id, state)
            try:
                page[step] = self._step(step, batch_id, number, options, page, cancel)
            except ToonixError as exc:
                page[step], page["error"] = "failed", f"{step}: {exc.message}"
                if isinstance(exc, ProviderStopped) or exc.code in STOP_CODES:
                    state["error"] = exc.message
                    cancel.set()
            except Exception as exc:                        # one broken page never stops the chapter
                log.exception("AutoPilot %s failed on %s page %d", step, batch_id, number)
                page[step], page["error"] = "failed", f"{step}: {exc}"
            if page[step] == "failed":
                for later in STEPS[STEPS.index(step) + 1:]:
                    page[later] = "skipped"
                break
        page["warnings"] = {k: v for k, v in page["warnings"].items() if v}
        if not page["warnings"]:
            page.pop("warnings", None)
        self._save(batch_id, state)

    def _step(self, step: str, batch_id: str, number: int, options: dict, page: dict, cancel: threading.Event) -> str:
        warn = page["warnings"][step] = []
        if step == "translate":
            # keep_edited: lines the user wrote by hand are never replaced; cancel_event: Stop reaches the provider call
            out = self.regions.translate(batch_id, number, {**options, "keep_edited": True, "cancel_event": cancel})
            if out.get("error_code") in STOP_CODES:
                raise ProviderStopped(out.get("warning") or "The translation provider refused the request.")
            if out.get("failed"):
                warn.append(f"{out['failed']} line(s) not translated" + (f": {out['warning']}" if out.get("warning") else ""))
            return "warning" if out.get("failed") else "done"
        if step == "clean":
            restored = self.regions.restore_unread(batch_id, number)
            if restored:
                warn.append(f"{restored} area(s) with no readable text kept as in the original")
            self.regions.clean(batch_id, number)
            return "warning" if restored else "done"
        if step == "place":
            self.regions.place_regions(batch_id, number)
            return "done"
        out = self.regions.apply_typeset(batch_id, [number])
        for report in out["pages"]:
            if report.get("overflow"):
                warn.append(f"{len(report['overflow'])} text box(es) too small for the text")
            if report.get("missing"):
                warn.append("font not on the server, default used: " + ", ".join(report["missing"]))
        page_doc = ((self.regions.typeset_doc(batch_id) or {}).get("pages") or {}).get(str(number)) or {}
        crowded = overlapping(page_doc.get("boxes") or [])
        if crowded:
            warn.append(f"{crowded} text box(es) overlap another")
        return "warning" if warn else "done"


def register_autopilot(app: FastAPI, pilot: AutoPilot) -> None:
    async def body_of(request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            body = None
        if body is not None and not isinstance(body, dict):
            raise InvalidOptionsError("Send a JSON object.")
        return body or {}

    @app.post("/api/batches/{batch_id}/autopilot")
    async def start_autopilot(batch_id: str, request: Request):
        return await run_in_threadpool(pilot.start, batch_id, await body_of(request))

    @app.get("/api/batches/{batch_id}/autopilot")
    async def autopilot_status(batch_id: str):
        return await run_in_threadpool(pilot.status, batch_id)

    @app.post("/api/batches/{batch_id}/autopilot/cancel")
    async def cancel_autopilot(batch_id: str):
        return await run_in_threadpool(pilot.cancel, batch_id)

    @app.post("/api/batches/{batch_id}/autopilot/review")
    async def review_autopilot_page(batch_id: str, request: Request):
        return await run_in_threadpool(pilot.review, batch_id, await body_of(request))
