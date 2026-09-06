from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import models  # noqa: F401  (ensure all tables are registered)
from .api.v1 import api_router
from .core import config
from .core.database import Base, async_engine
from .core.rate_limit import limiter
from .services.event_bus import bus

_CORS_ORIGINS = config.settings.cors_origins if isinstance(config.settings.cors_origins, list) else [config.settings.cors_origins]

# Guard against misconfiguration: allow_credentials=True with a wildcard
# origin lets any website send credentialed requests. The config layer also
# rejects this at Settings validation time; this is a defensive second line.
if "*" in _CORS_ORIGINS:
    raise RuntimeError(
        "Refusing to start: allow_credentials=True cannot be combined with "
        "cors_origins containing '*'. Configure explicit origins instead."
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables on the async engine (used by async register/login flows).
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    bus.start()
    yield
    await async_engine.dispose()


app = FastAPI(title="Relog", lifespan=lifespan)
app.state.limiter = limiter

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(429)
async def rate_limit_handler(request: Request, exc):
    return JSONResponse(
        status_code=429,
        content={"detail": "Rate limit exceeded. Try again shortly."},
    )


app.include_router(api_router)


@app.get("/health")
def health():
    return {"status": "ok"}


# Serve the web dashboard (mounted last so /api, /health and /docs win).
_frontend = Path(__file__).resolve().parents[2] / "frontend"
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=str(_frontend), html=True), name="frontend")