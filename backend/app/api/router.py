from fastapi import APIRouter

from backend.app.api.ai import router as ai_router
from backend.app.api.health import router as health_router
from backend.app.api.knowledge import router as knowledge_router
from backend.app.api.review import router as review_router
from backend.app.api.review_novel import router as review_novel_router
from backend.app.api.sql_execution import router as sql_router
from backend.app.api.ui_data import router as ui_router
from backend.app.api.upload import router as upload_router

api_router = APIRouter()
api_router.include_router(ai_router)
api_router.include_router(health_router)
api_router.include_router(knowledge_router)
api_router.include_router(review_router)
api_router.include_router(review_novel_router)
api_router.include_router(sql_router)
api_router.include_router(ui_router)
api_router.include_router(upload_router)

