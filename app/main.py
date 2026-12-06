from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.core.config import settings
from app.services import database


@asynccontextmanager
async def lifespan(_: FastAPI):
    database.init_db()
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="Aria · GPT-Live Multi-Agent AI Receptionist",
        lifespan=lifespan,
    )
    application.mount("/static", StaticFiles(directory=settings.static_dir), name="static")
    application.include_router(router)
    return application


app = create_app()
