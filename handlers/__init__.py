from aiogram import Router
from handlers.teacher import router as teacher_router
from handlers.common import router as common_router
from handlers.homework import router as homework_router
from handlers.probniki import router as probniki_router
from handlers.admin import router as admin_router


def setup_routers() -> Router:
    root = Router()
    root.include_router(teacher_router)
    root.include_router(common_router)
    root.include_router(homework_router)
    root.include_router(probniki_router)
    root.include_router(admin_router)
    return root
