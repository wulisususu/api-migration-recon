from __future__ import annotations

from fastapi import APIRouter, Depends

from ..db import get_db
from ..envelope import ok

router = APIRouter(prefix="/v2/branches", tags=["branches"])


@router.get("")
def list_branches(db=Depends(get_db)):
    rows = db.execute("SELECT id, name, city FROM branches ORDER BY id").fetchall()
    return ok([{"id": r["id"], "name": r["name"], "city": r["city"]} for r in rows])
