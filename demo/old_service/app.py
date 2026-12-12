"""社区图书借阅系统 · 旧服务（Flask）。"""
from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone

from flask import Flask, g, jsonify, request

CST = timezone(timedelta(hours=8))


def create_app(db_path: str) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = str(db_path)

    def get_db() -> sqlite3.Connection:
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DB_PATH"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def today() -> date:
        return date.fromisoformat(os.environ.get("LIBRARY_TODAY", "2026-12-15"))

    def ok(data):
        return jsonify({
            "code": 0,
            "msg": "ok",
            "data": data,
            "traceId": uuid.uuid4().hex,
            "serverTime": datetime.now(CST).isoformat(timespec="milliseconds"),
        })

    def fail(code: int, msg: str):
        return jsonify({
            "code": code,
            "msg": msg,
            "data": None,
            "traceId": uuid.uuid4().hex,
            "serverTime": datetime.now(CST).isoformat(timespec="milliseconds"),
        })

    # ---------------- 图书 ----------------

    @app.get("/api/books")
    def list_books():
        page = request.args.get("page", 1, type=int)
        size = request.args.get("size", 10, type=int)
        db = get_db()
        total = db.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        rows = db.execute(
            "SELECT id, title, author_name, category, price FROM books ORDER BY id LIMIT ? OFFSET ?",
            (size, (page - 1) * size),
        ).fetchall()
        items = [
            {"id": r["id"], "title": r["title"], "authorName": r["author_name"],
             "category": r["category"], "price": r["price"]}
            for r in rows
        ]
        return ok({"list": items, "total": total, "pageNo": page, "pageSize": size})

    @app.get("/api/books/search")
    def search_books():
        keyword = request.args.get("keyword")
        category = request.args.get("category")
        if not keyword:
            return fail(40002, "keyword is required")
        db = get_db()
        if category:
            rows = db.execute(
                "SELECT id, title, author_name, category FROM books WHERE title LIKE ? AND category = ? ORDER BY id",
                (f"%{keyword}%", category),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT id, title, author_name, category FROM books WHERE title LIKE ? ORDER BY id",
                (f"%{keyword}%",),
            ).fetchall()
        return ok([
            {"id": r["id"], "title": r["title"], "authorName": r["author_name"], "category": r["category"]}
            for r in rows
        ])

    @app.get("/api/books/<int:book_id>")
    def get_book(book_id: int):
        row = get_db().execute(
            "SELECT id, title, author_name, category, publish_date, price FROM books WHERE id = ?",
            (book_id,),
        ).fetchone()
        if row is None:
            return fail(40400, "book not found")
        return ok({
            "id": row["id"],
            "title": row["title"],
            "authorName": row["author_name"],
            "category": row["category"],
            "publishDate": row["publish_date"],
            "price": row["price"],
        })

    @app.get("/api/books/<int:book_id>/stock")
    def get_stock(book_id: int):
        rows = get_db().execute(
            "SELECT s.branch_id, b.name, s.qty FROM stock s JOIN branches b ON b.id = s.branch_id "
            "WHERE s.book_id = ? ORDER BY s.branch_id",
            (book_id,),
        ).fetchall()
        return ok({
            "bookId": book_id,
            "branches": [{"branchId": r["branch_id"], "branchName": r["name"], "qty": r["qty"]} for r in rows],
        })

    # ---------------- 读者 ----------------

    @app.get("/api/readers")
    def list_readers():
        city = request.args.get("city")
        db = get_db()
        if city is not None:
            known = db.execute("SELECT 1 FROM branches WHERE city = ? LIMIT 1", (city,)).fetchone()
            if known is None:
                return fail(40001, "invalid city")
            rows = db.execute("SELECT id, name, city FROM readers WHERE city = ? ORDER BY id", (city,)).fetchall()
        else:
            rows = db.execute("SELECT id, name, city FROM readers ORDER BY id").fetchall()
        return ok([{"id": r["id"], "name": r["name"], "city": r["city"]} for r in rows])

    @app.get("/api/readers/<int:reader_id>/profile")
    def get_profile(reader_id: int):
        row = get_db().execute(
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

    @app.get("/api/readers/<int:reader_id>/history")
    def get_history(reader_id: int):
        rows = get_db().execute(
            "SELECT l.id, b.title, l.loan_date, l.return_date FROM loans l JOIN books b ON b.id = l.book_id "
            "WHERE l.reader_id = ? ORDER BY l.id",
            (reader_id,),
        ).fetchall()
        return ok([
            {"loanId": r["id"], "bookTitle": r["title"], "loanDate": r["loan_date"], "returnDate": r["return_date"]}
            for r in rows
        ])

    # ---------------- 借阅 ----------------

    @app.get("/api/loans")
    def list_loans():
        page = request.args.get("page", 1, type=int)
        size = request.args.get("size", 10, type=int)
        db = get_db()
        count = db.execute("SELECT COUNT(*) FROM loans").fetchone()[0]
        rows = db.execute(
            "SELECT id, book_id, reader_id, loan_date, due_date, fee FROM loans ORDER BY id LIMIT ? OFFSET ?",
            (size, (page - 1) * size),
        ).fetchall()
        items = [
            {"id": r["id"], "bookId": r["book_id"], "readerId": r["reader_id"],
             "loanDate": r["loan_date"], "dueDate": r["due_date"], "fee": r["fee"]}
            for r in rows
        ]
        return ok({"data": items, "count": count})

    @app.get("/api/loans/overdue")
    def overdue_loans():
        rows = get_db().execute(
            "SELECT l.id, l.book_id, l.reader_id, l.due_date, p.days_overdue, p.amount "
            "FROM loans l JOIN loan_penalty p ON p.loan_id = l.id WHERE l.return_date IS NULL ORDER BY l.id"
        ).fetchall()
        return ok([
            {"loanId": r["id"], "bookId": r["book_id"], "readerId": r["reader_id"], "dueDate": r["due_date"],
             "daysOverdue": r["days_overdue"], "penalty": r["amount"]}
            for r in rows
        ])

    @app.get("/api/loans/<int:loan_id>")
    def get_loan(loan_id: int):
        row = get_db().execute(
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
            "readerName": row["name"],
            "loanDate": row["loan_date"],
            "dueDate": row["due_date"],
            "returnDate": row["return_date"],
            "fee": row["fee"],
        })

    @app.post("/api/loans")
    def create_loan():
        body = request.get_json(silent=True) or {}
        missing = [k for k in ("bookId", "readerId", "branchId") if k not in body]
        if missing:
            return fail(40003, "missing field: " + ", ".join(missing))
        loan_date = today()
        due_date = loan_date + timedelta(days=30)
        db = get_db()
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

    # ---------------- 分馆、报表、分类 ----------------

    @app.get("/api/branches")
    def list_branches():
        rows = get_db().execute("SELECT id, name, city FROM branches ORDER BY id").fetchall()
        return ok([{"id": r["id"], "name": r["name"], "city": r["city"]} for r in rows])

    @app.get("/api/branches/<int:branch_id>/stats")
    def branch_stats(branch_id: int):
        db = get_db()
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

    @app.get("/api/reports/monthly")
    def monthly_report():
        month = request.args.get("month")
        if not month:
            return fail(40004, "month is required")
        row = get_db().execute(
            "SELECT month, loan_count, fee_total, new_readers FROM report_snapshot WHERE month = ?", (month,)
        ).fetchone()
        if row is None:
            return fail(40400, "report not found")
        return ok({"month": row["month"], "loanCount": row["loan_count"],
                   "feeTotal": row["fee_total"], "newReaders": row["new_readers"]})

    @app.get("/api/categories")
    def list_categories():
        rows = get_db().execute("SELECT code, name FROM categories ORDER BY sort").fetchall()
        return ok([{"code": r["code"], "name": r["name"]} for r in rows])

    return app
