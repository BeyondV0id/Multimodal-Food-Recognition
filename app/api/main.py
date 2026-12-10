"""FastAPI entry point. Express serves the application frontend."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool

from app.api.account import router as account_router
from app.api.auth import router as auth_router
from app.api.errors import register_errors
from app.api.routes import RequestBudget, router
from app.config import Settings
from app.core.constants import APP_VERSION
from app.core.store import AnalysisStore
from app.db.schema import init_db
from app.db.seed import seed
from app.db.userdb import UserDatabase
from app.rag.catalog import CATALOG_VERSION


def create_app(config: Settings | None = None) -> FastAPI:
    settings = config or Settings.from_env()
    store = AnalysisStore(settings)
    users = UserDatabase(
        settings.session_db_url,
        fallback_url=f"sqlite:///{(settings.sqlite_path.parent / 'users.db').as_posix()}",
        allow_fallback=settings.app_env != "production",
    )

    def initialize() -> None:
        if store.config.kb_version != CATALOG_VERSION:
            raise ValueError(f"The bundled knowledge base version is {CATALOG_VERSION}.")
        with store.connection() as conn:
            init_db(conn)
            seed(conn)
        users.init()
        store.purge_images()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await run_in_threadpool(initialize)
        yield

    app = FastAPI(
        title="Meal Photo Nutrition API",
        version=APP_VERSION,
        lifespan=lifespan,
    )
    app.state.store = store
    app.state.users = users
    app.state.settings = settings
    app.state.budget = RequestBudget()
    register_errors(app)
    app.include_router(auth_router)
    app.include_router(account_router)
    app.include_router(router)
    return app


app = create_app()
