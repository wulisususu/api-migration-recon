"""社区图书借阅系统 · v2 服务（FastAPI）。"""
from __future__ import annotations

from fastapi import FastAPI

from .routes import books, branches, categories, loans, readers, reports


def create_app(db_path: str) -> FastAPI:
    app = FastAPI(title="社区图书借阅系统 v2")
    app.state.db_path = str(db_path)
    for module in (books, readers, loans, branches, reports, categories):
        app.include_router(module.router)
    return app
