from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Body, Depends, Query

from ..db import get_db
from ..envelope import fail, ok
from ..timeutil import to_epoch_ms, today

router = APIRouter(prefix="/v2/loans", tags=["loans"])


@router.get("")
def list_loans(page: int = 1, page_size: int = Query(10, alias="pageSize"), db=Depends(get_db)):
    total = db.execute("SELECT COUNT(*) FROM loans").fetchone()[0]
    rows = db.execute(
        "SELECT id, book_id, reader_id, loan_date, due_date, fee FROM loans ORDER BY id LIMIT ? OFFSET ?",
        (page_size, (page - 1) * page_size),
    ).fetchall()
    items = [
        {"id": r["id"], "bookId": r["book_id"], "readerId": r["reader_id"],
         "loanDate": r["loan_date"], "dueDate": r["due_date"], "fee": float(r["fee"])}
        for r in rows
    ]
    return ok({"items": items, "total": total, "page": page, "pageSize": page_size})


@router.get("/overdue")
def overdue_loans(db=Depends(get_db)):
    rows = db.execute(
        "SELECT l.id, l.book_id, l.reader_id, l.due_date, p.days_overdue, p.amount "
        "FROM loans l JOIN loan_penalty p ON p.loan_id = l.id WHERE l.return_date IS NULL ORDER BY l.id"
    ).fetchall()
    return ok([
        {"loanId": r["id"], "bookId": r["book_id"], "readerId": r["reader_id"], "dueDate": r["due_date"],
         "daysOverdue": r["days_overdue"], "penalty": r["amount"]}
        for r in rows
    ])


@router.get("/{loan_id}")
def get_loan(loan_id: int, db=Depends(get_db)):
    row = db.execute(
        "SELECT l.id, l.book_id, b.title, l.reader_id, r.name, l.loan_date, l.due_date, l.return_date, l.fee "
        "FROM loans l JOIN books b ON b.id = l.book_id JOIN readers r ON r.id = l.reader_id WHERE l.id = ?",
        (loan_id,),
    ).fetchone()
    if row is None:
        return fail(40400, "loan not found")
    return ok({
        "id": row["id"],
        "bookId": row["book_id"],
        "bookTitle": row["title"],
        "readerId": row["reader_id"],
        "borrowerName": row["name"],
        "loanDate": row["loan_date"],
        "dueDate": to_epoch_ms(row["due_date"]),
        "returnDate": row["return_date"],
        "fee": row["fee"],
    })


@router.post("")
def create_loan(body: dict | None = Body(default=None), db=Depends(get_db)):
    body = body or {}
    missing = [k for k in ("bookId", "readerId", "branchId") if k not in body]
    if missing:
        return fail(40003, "missing field: " + ", ".join(missing))
    loan_date = today()
    due_date = loan_date + timedelta(days=30)
    cur = db.execute(
        "INSERT INTO loans (book_id, reader_id, branch_id, loan_date, due_date, return_date, fee) "
        "VALUES (?, ?, ?, ?, ?, NULL, '0.00')",
        (body["bookId"], body["readerId"], body["branchId"], loan_date.isoformat(), due_date.isoformat()),
    )
    db.commit()
    return ok({
        "id": cur.lastrowid,
        "bookId": body["bookId"],
        "readerId": body["readerId"],
        "branchId": body["branchId"],
        "loanDate": loan_date.isoformat(),
        "dueDate": due_date.isoformat(),
        "fee": "0.00",
    })
