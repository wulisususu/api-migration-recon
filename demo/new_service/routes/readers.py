from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends

from ..db import get_db
from ..envelope import fail, ok

router = APIRouter(prefix="/v2/readers", tags=["readers"])

City = Literal["盐城", "南京", "苏州", "无锡"]
LEVEL_NAMES = {1: "BRONZE", 2: "SILVER", 3: "GOLD"}


@router.get("")
def list_readers(city: City | None = None, db=Depends(get_db)):
    rows = db.execute("SELECT id, name, city FROM readers ORDER BY id").fetchall()
    return ok([{"id": r["id"], "name": r["name"], "city": r["city"]} for r in rows])


@router.get("/{reader_id}/profile")
def get_profile(reader_id: int, db=Depends(get_db)):
    row = db.execute(
        "SELECT id, name, city, member_level, phone, email, joined_on FROM readers WHERE id = ?",
        (reader_id,),
    ).fetchone()
    if row is None:
        return fail(40400, "reader not found")
    return ok({
        "id": row["id"],
        "name": row["name"],
        "city": row["city"],
        "memberLevel": LEVEL_NAMES.get(row["member_level"], "UNKNOWN"),
        "phone": row["phone"],
        "email": row["email"],
        "joinedOn": row["joined_on"],
    })
