"""统一响应外壳，和旧服务保持一致：code、msg、data、traceId、serverTime。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))


def _wrap(code: int, msg: str, data):
    return {
        "code": code,
        "msg": msg,
        "data": data,
        "traceId": uuid.uuid4().hex,
        "serverTime": datetime.now(CST).isoformat(timespec="milliseconds"),
    }


def ok(data):
    return _wrap(0, "ok", data)


def fail(code: int, msg: str):
    return _wrap(code, msg, None)
