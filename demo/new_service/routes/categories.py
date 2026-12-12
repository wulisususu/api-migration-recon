from __future__ import annotations

from fastapi import APIRouter, Depends

from ..db import get_db
from ..envelope import ok

router = APIRouter(prefix="/v2/categories", tags=["categories"])


@router.get("")
def list_categories(db=Depends(get_db)):
    rows = db.execute("SELECT code, name FROM categories ORDER BY sort").fetchall()
    return ok([{"code": r["code"], "name": r["name"]} for r in rows])
