from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.adapters import build_adapters
from app.api.routes import router as api_router
from app.core.cache import CacheService
from app.core.config import Settings, get_settings
from app.core.http_client import QuickCheckHttpClient
from app.mcp.server import configure_runtime, mcp, reset_runtime
from app.services.aggregator import PriceAggregator


def _resolve_frontend_dist(cfg: Settings) -> Path | None:
    if not cfg.serve_frontend:
        return None
    parents = Path(__file__).resolve().parents
    candidates: list[Path] = []
    if cfg.frontend_dist_dir:
        candidates.append(Path(cfg.frontend_dist_dir))
    if len(parents) > 1:
        candidates.append(parents[1] / "frontend_dist")
    if len(parents) > 2:
        candidates.append(parents[2] / "frontend_dist")
    if len(parents) > 3:
        candidates.append(parents[3] / "frontend" / "dist")
    for path in candidates:
        if (path / "index.html").is_file():
            return path
    return None


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    mcp_app = mcp.http_app(path="/")

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        http_client = QuickCheckHttpClient(cfg)
        cache = CacheService(cfg)
        adapters = build_adapters(http_client, mode=cfg.adapter_mode)
        aggregator = PriceAggregator(adapters, cache, cfg)

        fastapi_app.state.settings = cfg
        fastapi_app.state.http_client = http_client
        fastapi_app.state.cache = cache
        fastapi_app.state.aggregator = aggregator
        configure_runtime(cfg, cache, aggregator, http_client=http_client)

        try:
            async with mcp_app.lifespan(fastapi_app):
                yield
        finally:
            reset_runtime()
            await cache.close()
            await http_client.close()

    fastapi_app = FastAPI(
        title=cfg.app_name,
        version="0.2.0",
        debug=cfg.debug,
        lifespan=lifespan,
    )
    fastapi_app.state.settings = cfg

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    fastapi_app.include_router(api_router, prefix="/api/v1")
    fastapi_app.mount("/mcp", mcp_app)

    frontend_dist = _resolve_frontend_dist(cfg)
    if frontend_dist is not None:
        fastapi_app.mount(
            "/",
            StaticFiles(directory=str(frontend_dist), html=True),
            name="frontend",
        )
    else:
        @fastapi_app.get("/", tags=["system"])
        def root() -> dict[str, str]:
            return {
                "name": cfg.app_name,
                "adapter_mode": cfg.adapter_mode,
                "docs": "/docs",
                "health": "/api/v1/health",
                "mcp": "/mcp/",
            }

    return fastapi_app


app = create_app()
