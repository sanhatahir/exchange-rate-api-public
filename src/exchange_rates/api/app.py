"""Public country cross-rate API backed by a read-only reporting database role."""
import logging
import time
from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool, PoolTimeout, TooManyRequests

from exchange_rates.database.connections import connection_kwargs

logger = logging.getLogger(__name__)
@asynccontextmanager
async def lifespan(app):
    with ConnectionPool(kwargs=connection_kwargs(), min_size=1, max_size=5,
                        max_waiting=40, timeout=3, open=True,
                        check=ConnectionPool.check_connection) as pool:
        pool.wait(timeout=15)
        app.state.pool = pool
        yield


app = FastAPI(title="Country exchange rates", lifespan=lifespan)


@app.middleware("http")
async def request_logging(request: Request, call_next):
    request_id = str(uuid4())
    request.state.request_id = request_id
    started = time.monotonic()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Unexpected request failure request_id=%s", request_id)
        response = JSONResponse(status_code=500, content={"error": "internal_error", "request_id": request_id})
    response.headers["X-Request-ID"] = request_id
    logger.info("request_id=%s path=%s status=%s duration_ms=%.1f", request_id,
                request.url.path, response.status_code, (time.monotonic() - started) * 1000)
    return response


@app.exception_handler(psycopg.Error)
@app.exception_handler(PoolTimeout)
@app.exception_handler(TooManyRequests)
async def database_error(request, exc):
    logger.error("Database failure request_id=%s type=%s", request.state.request_id, type(exc).__name__)
    return JSONResponse(status_code=503, content={"error": "database_unavailable", "request_id": request.state.request_id})



from exchange_rates.api.routes import router

app.include_router(router)
