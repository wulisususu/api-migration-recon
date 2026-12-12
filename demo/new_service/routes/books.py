from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..db import get_db
from ..envelope import fail, ok
from ..timeutil import to_iso_datetime

router = APIRouter(prefix="/v2/books", tags=["books"])


@router.get("")
def list_books(current: int = 1, size: int = 10, db=Depends(get_db)):
    total = db.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    rows = db.execute(
        "SELECT id, title, author_name, category, price FROM books ORDER BY id LIMIT ? OFFSET ?",
        (size, (current - 1) * size),
    ).fetchall()
    records = [
        {"id": r["id"], "title": r["title"], "authorName": r["author_name"],
         "category": r["category"], "price": float(r["price"])}
        for r in rows
    ]
    return ok({"records": records, "total": total, "current": current, "size": size})


@router.get("/search")
def search_books(keyword: str | None = None, category: str | None = None, db=Depends(get_db)):
    if not keyword:
        raise HTTPException(status_code=400, detail="keyword is required")
    rows = db.execute(
        "SELECT id, title, author_name, category FROM books WHERE title LIKE ? ORDER BY id",
        (f"%{keyword}%",),
    ).fetchall()
    return ok([
        {"id": r["id"], "title": r["title"], "authorName": r["author_name"], "category": r["category"]}
        for r in rows
    ])


@router.get("/{book_id}")
def get_book(book_id: int, db=Depends(get_db)):
    row = db.execute(
        "SELECT id, title, author_name, category, publish_date, price FROM books WHERE id = ?",
        (book_id,),
    ).fetchone()
    if row is None:
        return fail(40400, "book not found")
    return ok({
        "id": row["id"],
        "title": row["title"],
        "author": row["author_name"],
        "category": row["category"],
        "publishDate": to_iso_datetime(row["publish_date"]),
        "price": row["price"],
    })


@router.get("/{book_id}/stock")
def get_stock(book_id: int, db=Depends(get_db)):
    rows = db.execute(
        "SELECT s.branch_id, b.name, s.qty FROM stock s JOIN branches b ON b.id = s.branch_id "
        "WHERE s.book_id = ? ORDER BY s.branch_id",
        (book_id,),
    ).fetchall()
    return ok({
        "bookId": book_id,
        "branches": [{"branchId": r["branch_id"], "branchName": r["name"], "available": r["qty"]} for r in rows],
    })
