"""一次运行的记录：证据、差异事实、调用记录，写到 runs/<run_id>/ 下。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .compare import DiffFact
from .runner import CallRecord

CST = timezone(timedelta(hours=8))
MAX_EXCERPT = 20_000


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RunStore:
    def __init__(self, root: str | Path, *, persist: bool = True) -> None:
        self.root = Path(root)
        self.persist = persist
        day = datetime.now(CST).strftime("%Y%m%d")
        seq = 1
        if persist:
            self.root.mkdir(parents=True, exist_ok=True)
            pattern = re.compile(rf"run-{day}-(\d{{3}})$")
            taken = [int(m.group(1)) for p in self.root.iterdir() if (m := pattern.match(p.name))]
            seq = max(taken, default=0) + 1
        self.run_id = f"run-{day}-{seq:03d}"
        self.dir = self.root / self.run_id
        if persist:
            self.dir.mkdir()
        self.evidence: list[dict] = []
        self.diffs: list[dict] = []
        self.calls: list[dict] = []

    def add_evidence(self, item_id: str, kind: str, locator: str, excerpt: str) -> str:
        excerpt = excerpt if len(excerpt) <= MAX_EXCERPT else excerpt[:MAX_EXCERPT] + "…（已截断）"
        ev_id = f"ev-{len(self.evidence) + 1}"
        self.evidence.append({
            "id": ev_id, "item_id": item_id, "kind": kind, "locator": locator,
            "excerpt": excerpt, "sha256": sha256_text(excerpt), "run_id": self.run_id, "captured_at": now_iso(),
        })
        return ev_id

    def add_call(self, item_id: str, rec: CallRecord) -> str:
        self.calls.append({"item_id": item_id, **rec.to_dict()})
        if rec.blocked:
            excerpt = json.dumps({"label": rec.label, "method": rec.method, "url": rec.url,
                                  "blocked": True, "note": rec.note}, ensure_ascii=False)
        else:
            excerpt = json.dumps({"label": rec.label, "method": rec.method, "url": rec.url, "json": rec.json_body,
                                  "status": rec.status, "error": rec.error, "body": rec.body},
                                 ensure_ascii=False, indent=1)
        return self.add_evidence(item_id, "runtime", f"{rec.method} {rec.url}（{rec.label}）", excerpt)

    def add_diff(self, item_id: str, fact: DiffFact, evidence_ids: list[str]) -> DiffFact:
        fact.id = f"df-{len(self.diffs) + 1}"
        fact.evidence_ids = list(evidence_ids)
        self.diffs.append({"item_id": item_id, **fact.to_dict()})
        return fact

    def write_json(self, name: str, data: Any) -> Path | None:
        if not self.persist:
            return None
        path = self.dir / name
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def write_text(self, name: str, text: str) -> Path | None:
        if not self.persist:
            return None
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def flush(self) -> None:
        if not self.persist:
            return
        for name, rows in (("evidence.jsonl", self.evidence), ("diffs.jsonl", self.diffs), ("calls.jsonl", self.calls)):
            with (self.dir / name).open("w", encoding="utf-8") as f:
                for row in rows:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
