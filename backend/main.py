"""图书管理 API 入口，使用已有 MySQL 业务表。"""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from config import settings
from database import engine, lab_engine
from exceptions import register_exception_handler
from routers.book import router as book_router
from routers.user import router as user_router
from routers.circulation import router as circulation_router
from routers.reading import router as reading_router
from routers.management import router as management_router
from routers.reports import router as reports_router
from sqlalchemy import text


@asynccontextmanager
async def lifespan(app: FastAPI):
    """管理 app 的数据库连接池生命周期。"""
    try:
        async with engine.connect() as conn:
            if not await conn.scalar(
                text(
                    "SELECT COUNT(*) FROM information_schema.views WHERE table_schema=DATABASE() AND table_name='v_book_inventory'"
                )
            ):
                raise RuntimeError(
                    "当前库尚未升级。课程演示请使用 start-demo.cmd 启动独立演示库。"
                )
        yield
    finally:
        if lab_engine is not engine:
            await lab_engine.dispose()
        await engine.dispose()


app = FastAPI(title="图书管理API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
register_exception_handler(app)
app.include_router(book_router)
app.include_router(user_router)
app.include_router(circulation_router)
app.include_router(reading_router)
app.include_router(management_router)
app.include_router(reports_router)


@app.get("/environment")
async def environment():
    """仅公布演示标志，避免暴露连接配置。"""
    return {"code": 200, "msg": "ok", "data": {"demo": settings.QINGYE_DEMO}}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
