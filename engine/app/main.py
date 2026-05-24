from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

from app.api.v1.routes import router as v1_router
from app.config import get_settings
from app.crypto.signing import SigningKey
from app.seal.scheduler import SealScheduler
from app.storage.factory import create_storage


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    storage = create_storage(settings)
    if settings.storage_backend == "sqlite":
        await storage.init_schema()
    signing_key = SigningKey.load_or_generate(settings.signing_key_path)
    sealer = SealScheduler(storage, signing_key, settings)

    app.state.storage = storage
    app.state.signing_key = signing_key
    app.state.sealer = sealer
    app.state.settings = settings

    await sealer.start()
    yield
    await sealer.stop()
    await storage.close()


def create_app() -> FastAPI:
    settings = get_settings()
    limiter = Limiter(key_func=get_remote_address, default_limits=[f"{settings.rate_limit_per_minute}/minute"])

    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(SlowAPIMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/healthz")
    async def healthz():
        storage = app.state.storage
        ok = await storage.healthcheck()
        return {"status": "ok" if ok else "degraded", "storage": ok}

    app.include_router(v1_router)
    return app


app = create_app()
