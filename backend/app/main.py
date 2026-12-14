from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.router import api_router
from backend.app.core.config import get_settings
from backend.app.core.logging import setup_logging

settings = get_settings()
setup_logging(settings.log_level)
_logger = logging.getLogger("db_gradex.startup")


@asynccontextmanager
async def lifespan(application: FastAPI):
    _logger.info("[startup] DB-GradeX backend ready (demo reset happens on login)")
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="DB-GradeX backend API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router, prefix=settings.api_prefix)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
