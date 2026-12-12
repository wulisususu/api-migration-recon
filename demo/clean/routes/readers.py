from __future__ import annotations

from fastapi import APIRouter, Depends

from ..db import get_db
from ..envelope import fail, ok

router = APIRouter(prefix="/v2/readers", tags=["readers"])

@router.get("")
def list_readers(city: str | None = None, db=Depends(get_db)):
    if city is not None:
        known = db.execute("SELECT 1 FROM branches WHERE city = ? LIMIT 1", (city,)).fetchone()
        if known is None:
            return fail(40001, "invalid city")
        rows = db.execute("SELECT id, name, city FROM readers WHERE city = ? ORDER BY id", (city,)).fetchall()
    else:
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
        "memberLevel": row["member_level"],
        "phone": row["phone"],
        "email": row["email"],
        "joinedOn": row["joined_on"],
    })


@router.get("/{reader_id}/history")
def get_history(reader_id: int, db=Depends(get_db)):
    rows = db.execute(
        "SELECT l.id, b.title, l.loan_date, l.return_date FROM loans l JOIN books b ON b.id = l.book_id "
        "WHERE l.reader_id = ? ORDER BY l.id",
        (reader_id,),
    ).fetchall()
    return ok([
        {"loanId": r["id"], "bookTitle": r["title"], "loanDate": r["loan_date"], "returnDate": r["return_date"]}
        for r in rows
    ])
