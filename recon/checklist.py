"""清单导入：读取迁移清单和预期变更登记表，校验列和取值。"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

CHECKLIST_COLUMNS = [
    "id", "old_method", "old_path", "old_sample",
    "new_method", "new_path", "new_sample",
    "claimed_status", "writable", "note",
]
REGISTRY_COLUMNS = ["id", "item_id", "old_path", "new_path", "change", "description"]
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


class ChecklistError(ValueError):
    pass


@dataclass
class Endpoint:
    method: str
    path: str
    sample: dict = field(default_factory=dict)  # {"path": {...}, "query": {...}, "json": ...}

    def to_dict(self) -> dict:
        return {"method": self.method, "path": self.path, "sample": self.sample}


@dataclass
class ChecklistItem:
    id: str
    old: Endpoint
    new: Endpoint
    claimed_status: str
    writable: bool
    note: str
    row: int  # CSV 里的行号（表头是第 1 行）
    raw: str  # 原始行文本，作为清单证据的原文

    def to_dict(self) -> dict:
        return {
            "id": self.id, "old": self.old.to_dict(), "new": self.new.to_dict(),
            "claimed_status": self.claimed_status, "writable": self.writable, "note": self.note,
        }


@dataclass
class RegistryEntry:
    id: str
    item_id: str
    old_path: str
    new_path: str
    change: str
    description: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _parse_sample(text: str, where: str) -> dict:
    text = (text or "").strip()
    if not text:
        return {"path": {}, "query": {}, "json": None}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ChecklistError(f"{where}：样例请求不是合法 JSON（{exc.msg}）") from exc
    if not isinstance(data, dict):
        raise ChecklistError(f"{where}：样例请求必须是 JSON 对象")
    unknown = set(data) - {"path", "query", "json"}
    if unknown:
        raise ChecklistError(f"{where}：样例请求只认 path、query、json 三个键，多了 {sorted(unknown)}")
    return {"path": data.get("path") or {}, "query": data.get("query") or {}, "json": data.get("json")}


def _parse_bool(text: str, where: str) -> bool:
    value = (text or "").strip().lower()
    if value in {"true", "1", "yes", "是", "y"}:
        return True
    if value in {"false", "0", "no", "否", "n", ""}:
        return False
    raise ChecklistError(f"{where}：writable 只能是 true 或 false，实际是 {text!r}")


def load_checklist(path: str | Path) -> list[ChecklistItem]:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    reader = csv.DictReader(lines)
    missing = [c for c in CHECKLIST_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ChecklistError(f"{path.name}：缺少列 {missing}")
    items: list[ChecklistItem] = []
    seen: set[str] = set()
    for index, row in enumerate(reader, start=2):
        where = f"{path.name} 第 {index} 行"
        item_id = (row["id"] or "").strip()
        if not item_id:
            raise ChecklistError(f"{where}：id 为空")
        if item_id in seen:
            raise ChecklistError(f"{where}：id {item_id} 重复")
        seen.add(item_id)
        endpoints = []
        for side in ("old", "new"):
            method = (row[f"{side}_method"] or "").strip().upper()
            if method not in METHODS:
                raise ChecklistError(f"{where}：{side}_method 不认识：{method!r}")
            route = (row[f"{side}_path"] or "").strip()
            if not route.startswith("/"):
                raise ChecklistError(f"{where}：{side}_path 必须以 / 开头")
            endpoints.append(Endpoint(method, route, _parse_sample(row[f"{side}_sample"], f"{where} {side}_sample")))
        items.append(ChecklistItem(
            id=item_id,
            old=endpoints[0],
            new=endpoints[1],
            claimed_status=(row["claimed_status"] or "").strip(),
            writable=_parse_bool(row["writable"], where),
            note=(row["note"] or "").strip(),
            row=index,
            raw=lines[index - 1] if index - 1 < len(lines) else "",
        ))
    return items


def load_registry(path: str | Path | None) -> list[RegistryEntry]:
    if path is None:
        return []
    path = Path(path)
    if not path.exists():
        return []
    reader = csv.DictReader(path.read_text(encoding="utf-8-sig").splitlines())
    missing = [c for c in REGISTRY_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ChecklistError(f"{path.name}：缺少列 {missing}")
    return [RegistryEntry(**{c: (row[c] or "").strip() for c in REGISTRY_COLUMNS}) for row in reader]
