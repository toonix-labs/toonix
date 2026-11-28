"""Routes of the external translation providers (BYOK). Keys go in, never come out.

  GET    /api/translate/providers                      specs + config (key only as a mask) + default
  PUT    /api/translate/providers/{id}                 {api_key?, model?, base_url?, price_in?, price_out?, default?}
  DELETE /api/translate/providers/{id}/key             remove the saved key
  POST   /api/translate/providers/{id}/default         use this provider for engine "api"
  DELETE /api/translate/providers/default              no default provider
  POST   /api/translate/providers/{id}/models          {api_key?, base_url?} models the API offers
  POST   /api/translate/providers/{id}/test            {api_key?, model?, base_url?, target?} real translation of 2 lines
  GET    /api/translate/router                         Smart AI Router: mode, priority, per-provider enabled / eligible
  PUT    /api/translate/router                         {mode?: auto|economy|manual, priority?: [id], enabled?: {id: bool}}
  GET    /api/translate/usage?limit=50                 usage history + totals
  DELETE /api/translate/usage
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from ..core.providers import ProviderError, ProviderManager
from ..errors import ToonixError


class ProviderApiError(ToonixError):
    """A provider error with its own code and HTTP status (401 key refused, 402 no balance, 429 limit…)."""

    def __init__(self, exc: ProviderError):
        super().__init__(exc.message, details={"provider": exc.provider, "retry_after": exc.retry_after,
                                                      "state": exc.state or None,
                                                      "attempts": exc.attempts or None})
        self.code, self.status = exc.code, exc.http_status


def _opt(body: dict, name: str):
    value = body.get(name)
    return value if isinstance(value, str) and value.strip() else None


def register_translate_providers(app: FastAPI, manager: ProviderManager, read_json) -> None:
    async def run(fn, *args):
        try:
            return await run_in_threadpool(fn, *args)
        except ProviderError as exc:
            raise ProviderApiError(exc) from exc

    @app.get("/api/translate/providers")
    async def providers():
        return manager.public()

    @app.delete("/api/translate/providers/default")
    async def clear_default():
        return await run(manager.set_default, None)

    @app.put("/api/translate/providers/{pid}")
    async def update(pid: str, request: Request):
        return await run(manager.update, pid, await read_json(request))

    @app.delete("/api/translate/providers/{pid}/key")
    async def remove_key(pid: str):
        return await run(manager.remove_key, pid)

    @app.post("/api/translate/providers/{pid}/default")
    async def set_default(pid: str):
        return await run(manager.set_default, pid)

    @app.post("/api/translate/providers/{pid}/models")
    async def models(pid: str, request: Request):
        body = await read_json(request)
        purpose = "all" if body.get("all") is True else "translation"     # all = every model, flagged
        return {"models": await run(manager.list_models, pid, _opt(body, "api_key"), body.get("base_url"), purpose)}

    @app.post("/api/translate/providers/{pid}/test")
    async def test(pid: str, request: Request):
        body = await read_json(request)
        return await run(manager.test, pid, _opt(body, "api_key"), _opt(body, "model"), body.get("base_url"),
                         str(body.get("target") or "pt-BR"))

    @app.get("/api/translate/router")
    async def router():
        return manager.router_public()

    @app.put("/api/translate/router")
    async def set_router(request: Request):
        return await run(manager.set_router, await read_json(request))

    @app.get("/api/translate/usage")
    async def usage(limit: int = 50):
        return manager.usage.summary(max(1, min(500, limit)))

    @app.delete("/api/translate/usage")
    async def clear_usage():
        manager.usage.clear()
        return manager.usage.summary()
