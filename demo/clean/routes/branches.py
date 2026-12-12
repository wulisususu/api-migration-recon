from __future__ import annotations

from fastapi import APIRouter, Depends

from ..db import get_db
from ..envelope import fail, ok

router = APIRouter(prefix="/v2/branches", tags=["branches"])


@router.get("")
def list_branches(db=Depends(get_db)):
    rows = db.execute("SELECT id, name, city FROM branches ORDER BY id").fetchall()
    return ok([{"id": r["id"], "name": r["name"], "city": r["city"]} for r in rows])


@router.get("/{branch_id}/stats")
def branch_stats(branch_id: int, db=Depends(get_db)):
    branch = db.execute("SELECT id, name FROM branches WHERE id = ?", (branch_id,)).fetchone()
    if branch is None:
        return fail(40400, "branch not found")
    titles = db.execute("SELECT COUNT(*) FROM stock WHERE branch_id = ?", (branch_id,)).fetchone()[0]
    total_qty = db.execute("SELECT COALESCE(SUM(qty), 0) FROM stock WHERE branch_id = ?", (branch_id,)).fetchone()[0]
    active = db.execute(
        "SELECT COUNT(*) FROM loans WHERE branch_id = ? AND return_date IS NULL", (branch_id,)
    ).fetchone()[0]
    return ok({"branchId": branch["id"], "name": branch["name"], "titles": titles,
               "totalQty": total_qty, "activeLoans": active})
