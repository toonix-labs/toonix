"""GET /api/tasks: every background task of this run in one list (read-only; Fase M8a).

The managers keep doing the work exactly as before; this only translates their states to one vocabulary:
waiting · preparing · running · paused · done · cancelled · failed · recovery_needed.
Not listed yet: the EasyOCR install (Settings shows it on its own). Update download: kind update_download.
Chapters carry project_id: the Tasks screen (M8b) only offers Discard for chapters in no project.
"""
from __future__ import annotations

from fastapi import FastAPI

_CLEAN = {"queued": "waiting", "running": "running", "done": "done", "failed": "failed", "cancelled": "cancelled",
          "interrupted": "recovery_needed"}
_DOWNLOAD = {"downloading": "running", "verifying": "preparing", "installing": "preparing", "done": "done",
             "error": "failed"}
_UPDATE = {"downloading": "running", "ready": "done", "installing": "done", "failed": "failed"}   # the download task


def _task(id_, kind, state, progress, message, started_at, **extra) -> dict:
    return {"id": id_, "kind": kind, "state": state, "progress": round(float(progress or 0), 3),
            "message": message or "", "started_at": started_at, **extra}


def collect(pipe, batches, jobs, pilot, models, updates=None) -> list[dict]:
    paused = bool(getattr(pipe, "cleaning_paused", False))

    def clean_state(value: str) -> str:
        state = _CLEAN.get(value, value)
        return "paused" if state == "running" and paused else state

    out = [_task(b.id, "chapter_clean", clean_state(b.status.value), b.progress, b.message, b.created_at,
                 total=len(b.inputs), processed=b.processed, project_id=b.project_id,
                 name=(b.options or {}).get("chapter_name") or "") for b in batches.all()]
    out += [_task(j.id, "page_clean", clean_state(j.status.value), j.progress, j.message, j.created_at)
            for j in jobs.list()]
    for batch_id in pilot.active():
        status = pilot.status(batch_id)
        done, pages = status["progress"]["done"], status["progress"]["pages"] or 1
        out.append(_task(f"autopilot-{batch_id}", "autopilot", "running", done / pages,
                         f"{done}/{status['progress']['pages']} pages", status.get("started_at"), chapter=batch_id))
    if models is not None:
        for model_id, d in models.downloads().items():
            out.append(_task(f"model-{model_id}", "model_download", _DOWNLOAD.get(d.state, d.state),
                             d.done / d.total if d.total else 0, d.error, d.started, model=model_id))
    update = updates.task() if updates is not None else None
    if update is not None:
        out.append(_task(f"update-{update['version']}", "update_download", _UPDATE.get(update["state"], update["state"]),
                         update["received"] / update["total"] if update["total"] else 0, update["error"],
                         update["started"], version=update["version"]))
    return sorted(out, key=lambda t: t["started_at"] or 0, reverse=True)


def register_tasks(app: FastAPI, pipe, batches, jobs, pilot) -> None:
    @app.get("/api/tasks")
    def tasks():
        return {"tasks": collect(pipe, batches, jobs, pilot, getattr(app.state, "translate_models", None),
                                 getattr(app.state, "updates", None))}
