import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from . import (
    auth,
    board,
    bot,
    case,
    community,
    customize,
    devices,
    diagnostics,
    imports,
    inventory,
    locations,
    logistics,
    maps,
)
from .db import connect


@asynccontextmanager
async def lifespan(app):
    case.start()
    yield
    case.stop()


app = FastAPI(
    lifespan=lifespan,
    title="Foxhole Hub",
    version="1.0.0",
    openapi_url=None if os.getenv("HUB_PRODUCTION") == "1" else "/openapi.json",
)
app.middleware("http")(diagnostics.record_errors)
app.add_exception_handler(HTTPException, diagnostics.http_error)
for module in (
    auth,
    diagnostics,
    devices,
    inventory,
    imports,
    locations,
    logistics,
    board,
    community,
    customize,
    maps,
    bot,
    case,
):
    app.include_router(module.router, prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "detail": [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        },
    )


@app.get("/api/health")
def health() -> dict[str, bool]:
    with connect() as db:
        db.execute("SELECT 1 FROM warehouses LIMIT 1")
    return {"ok": True}


@app.get("/api/v1/site")
def site() -> dict[str, str]:
    return {
        "brand": os.getenv("HUB_BRAND", "Foxhole Hub"),
        "regiment": os.getenv("HUB_REGIMENT", "HQ"),
    }
