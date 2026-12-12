from __future__ import annotations

from fastapi import APIRouter, Depends

from ..db import get_db
from ..envelope import fail, ok

router = APIRouter(prefix="/v2/reports", tags=["reports"])


@router.get("/monthly")
def monthly_report(month: str | None = None, db=Depends(get_db)):
    if not month:
        return fail(40004, "month is required")
    row = db.execute(
        "SELECT month, loan_count, fee_total, new_readers FROM report_snapshot WHERE month = ?", (month,)
    ).fetchone()
    if row is None:
        return fail(40400, "report not found")
    return ok({"month": row["month"], "loanCount": row["loan_count"],
               "feeTotal": row["fee_total"], "newReaders": row["new_readers"]})
