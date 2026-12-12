"""运行器：只读调用新旧接口，旧接口调两次用来降噪，拦截写请求，判断要不要短路。"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx

from .checklist import ChecklistItem, Endpoint

_FLASK_PARAM = re.compile(r"<(?:[a-zA-Z_]+:)?([a-zA-Z_][a-zA-Z0-9_]*)>")
_BRACE_PARAM = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::[^}]*)?\}")


def fill_path(template: str, params: dict) -> str:
    """把 /api/books/<id>、/v2/books/{id} 这类模板填成实际路径。"""
    def sub(match: re.Match) -> str:
        name = match.group(1)
        if name not in params:
            raise KeyError(f"样例请求缺少路径参数 {name}（模板 {template}）")
        return str(params[name])

    return _BRACE_PARAM.sub(sub, _FLASK_PARAM.sub(sub, template))


@dataclass
class CallRecord:
    side: str  # old / new
    label: str  # old#1 / old#2 / new
    method: str
    url: str
    query: dict
    json_body: Any
    status: int | None = None
    body: Any = None
    body_is_json: bool = False
    elapsed_ms: float = 0.0
    error: str | None = None
    blocked: bool = False
    note: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @property
    def ok(self) -> bool:
        return self.error is None and not self.blocked and self.status is not None and 200 <= self.status < 300


# 短路原因：命中汇总规则 1、2，到此为止，只留证据，不做字段比较，也不送模型
SHORT_WRITE_NOT_EXECUTED = "write_not_executed"
SHORT_NEW_ROUTE_MISSING = "new_route_missing"
SHORT_NEW_SERVER_ERROR = "new_server_error"
SHORT_NEW_CALL_FAILED = "new_call_failed"
SHORT_OLD_CALL_FAILED = "old_call_failed"

SHORT_REASON_TEXT = {
    SHORT_WRITE_NOT_EXECUTED: "写接口未执行（未开沙箱，或清单没有标明可写）",
    SHORT_NEW_ROUTE_MISSING: "新接口返回 404/405，疑似路由不存在",
    SHORT_NEW_SERVER_ERROR: "新接口返回 5xx",
    SHORT_NEW_CALL_FAILED: "新接口调用失败（连接错误或超时）",
    SHORT_OLD_CALL_FAILED: "旧接口调用失败，无法作为对照",
}


@dataclass
class ItemRun:
    item: ChecklistItem
    old1: CallRecord
    old2: CallRecord | None
    new: CallRecord
    short_circuit: str | None = None
    calls: list[CallRecord] = field(default_factory=list)


def _classify(old1: CallRecord, new: CallRecord) -> str | None:
    if new.blocked or old1.blocked:
        return SHORT_WRITE_NOT_EXECUTED
    if old1.error is not None or old1.status is None or not (200 <= old1.status < 300):
        return SHORT_OLD_CALL_FAILED
    if new.error is not None or new.status is None:
        return SHORT_NEW_CALL_FAILED
    if new.status in (404, 405):
        return SHORT_NEW_ROUTE_MISSING
    if new.status >= 500:
        return SHORT_NEW_SERVER_ERROR
    return None


class Runner:
    """old、new 是任意 httpx.Client：真实项目用 base_url，示例系统用进程内的传输层。"""

    def __init__(
        self,
        old: httpx.Client,
        new: httpx.Client,
        *,
        sandbox: bool = False,
        reset: Callable[[str], None] | None = None,
        noise_gap_ms: int = 5,
    ) -> None:
        self.clients = {"old": old, "new": new}
        self.sandbox = sandbox
        self.reset = reset
        self.noise_gap_ms = noise_gap_ms

    def _call(self, side: str, label: str, endpoint: Endpoint, writable: bool) -> CallRecord:
        sample = endpoint.sample
        query = sample.get("query") or {}
        body = sample.get("json")
        try:
            path = fill_path(endpoint.path, sample.get("path") or {})
        except KeyError as exc:
            return CallRecord(side, label, endpoint.method, endpoint.path, query, body, error=str(exc))
        client = self.clients[side]
        url = str(client.base_url).rstrip("/") + path + (("?" + urlencode(query)) if query else "")
        record = CallRecord(side, label, endpoint.method, url, query, body)

        if endpoint.method != "GET":
            if not (self.sandbox and writable):
                record.blocked = True
                record.note = "未开沙箱" if not self.sandbox else "清单没有标明可写"
                return record
            if self.reset is None:
                record.blocked = True
                record.note = "开了沙箱但没有配置重置方法"
                return record
            self.reset(side)  # 每次写调用前把这一侧的库恢复到快照

        started = time.perf_counter()
        try:
            resp = client.request(endpoint.method, path, params=query or None,
                                  json=body if endpoint.method != "GET" else None)
        except httpx.HTTPError as exc:
            record.error = f"{type(exc).__name__}: {exc}"
            record.elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            return record
        record.elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        record.status = resp.status_code
        try:
            record.body = resp.json()
            record.body_is_json = True
        except (json.JSONDecodeError, ValueError):
            record.body = resp.text[:2000]
        return record

    def run_item(self, item: ChecklistItem) -> ItemRun:
        old1 = self._call("old", "old#1", item.old, item.writable)
        old2 = None
        if not old1.blocked:
            time.sleep(self.noise_gap_ms / 1000)
            old2 = self._call("old", "old#2", item.old, item.writable)
        new = self._call("new", "new", item.new, item.writable)
        if old1.blocked and not new.blocked:
            new.blocked, new.note = True, old1.note
        calls = [c for c in (old1, old2, new) if c is not None]
        return ItemRun(item, old1, old2, new, _classify(old1, new), calls)
