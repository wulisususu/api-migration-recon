"""确认页面的数据层：读一次运行的记录，叠加示例判断和人工确认记录，按汇总规则算出每个接口的结论。

人工确认记录写在运行目录下的 review.json，不改动运行时采集的任何文件。
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..checklist import RegistryEntry, load_registry
from ..compare import DiffFact, Mapping, compare
from ..pipeline import KIND_TEXT
from . import samples

CST = timezone(timedelta(hours=8))
REVIEW_FILE = "review.json"

V_CONSISTENT = "一致"
V_EXPECTED = "预期差异"
V_DEFECT = "疑似缺陷"
V_GAP = "缺口"
V_MISMATCH = "清单与实际不符"
V_PENDING = "待确认"
T_NOISE = "噪声"
T_UNSURE = "无法判断"

VERDICT_ORDER = [V_PENDING, V_DEFECT, V_MISMATCH, V_GAP, V_EXPECTED, V_CONSISTENT]
TRIAGE_CHOICES = [V_DEFECT, V_EXPECTED, T_NOISE]
CATEGORIES = ["字段改名", "日期格式变化", "分页格式变化", "类型变化", "过滤条件未接上",
              "错误码变化", "缺表", "清单写已完成但路由不存在", "预期差异已登记"]

SHORT_NEXT_STEP = {
    "new_route_missing": "代码扫描（第 2 周）接入后，如果新服务里确实没有这个路由，按汇总规则 1 改判为“清单与实际不符”。",
    "new_server_error": "代码扫描（第 2 周）接入后，会检查这个接口依赖的表在新库里是否存在。",
    "write_not_executed": "开沙箱（--sandbox）并在清单里标明可写，才会真正调用写接口。",
}


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def diff_key(fact: DiffFact) -> str:
    return f"{fact.path}|{fact.kind}"


def _fact(d: dict) -> DiffFact:
    return DiffFact(**{k: d[k] for k in ("path", "kind", "old", "new", "count", "examples", "new_path", "id",
                                          "evidence_ids") if k in d})


# ---------------------------------------------------------------- 运行记录

@dataclass
class Run:
    dir: Path
    meta: dict
    items: list[dict]
    evidence: dict[str, dict]
    calls: dict[str, dict[str, dict]]  # item_id -> 调用标签 -> 调用记录（含响应体）
    registry: list[RegistryEntry]

    @property
    def id(self) -> str:
        return self.meta.get("run_id", self.dir.name)

    @property
    def version(self) -> str:
        cv = self.meta.get("code_version") or {}
        if cv.get("commit"):
            return cv["commit"][:12]
        return f"未提交，源码指纹 {str(cv.get('fingerprint', ''))[:12]}…"

    def item_ids(self) -> list[str]:
        return [row["item"]["id"] for row in self.items]

    def raw_item(self, item_id: str) -> dict | None:
        return next((row for row in self.items if row["item"]["id"] == item_id), None)


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_run(run_dir: Path, registry_path: Path | None = None) -> Run:
    run_dir = Path(run_dir)
    if not (run_dir / "items.json").exists():
        raise FileNotFoundError(f"{run_dir} 里没有 items.json，不是一次完整的运行")
    meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8")) if (run_dir / "run.json").exists() else {}
    items = json.loads((run_dir / "items.json").read_text(encoding="utf-8"))
    evidence = {row["id"]: row for row in _read_jsonl(run_dir / "evidence.jsonl")}
    calls: dict[str, dict[str, dict]] = {}
    for row in _read_jsonl(run_dir / "calls.jsonl"):
        calls.setdefault(row["item_id"], {})[row["label"]] = row
    registry = load_registry(registry_path) if registry_path else []
    return Run(run_dir, meta, items, evidence, calls, registry)


# ---------------------------------------------------------------- 人工确认记录

_LOCK = threading.Lock()


class ReviewState:
    def __init__(self, run_dir: Path) -> None:
        self.path = Path(run_dir) / REVIEW_FILE
        self.data: dict[str, Any] = {"mappings": {}, "triage": {}}
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))

    def mapping(self, item_id: str, mid: str) -> dict | None:
        return self.data["mappings"].get(item_id, {}).get(mid)

    def triage(self, item_id: str, key: str) -> dict | None:
        return self.data["triage"].get(item_id, {}).get(key)

    def set_mapping(self, item_id: str, mid: str, record: dict | None) -> None:
        bucket = self.data["mappings"].setdefault(item_id, {})
        if record is None:
            bucket.pop(mid, None)
        else:
            bucket[mid] = record

    def set_triage(self, item_id: str, key: str, record: dict | None) -> None:
        bucket = self.data["triage"].setdefault(item_id, {})
        if record is None:
            bucket.pop(key, None)
        else:
            bucket[key] = record

    def save(self) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)


def update_review(run_dir: Path, change) -> None:
    """读-改-写一次确认记录。change(state) 负责修改。"""
    with _LOCK:
        state = ReviewState(run_dir)
        change(state)
        state.save()


def reset_review(run_dir: Path) -> None:
    with _LOCK:
        path = Path(run_dir) / REVIEW_FILE
        if path.exists():
            path.unlink()


# ---------------------------------------------------------------- 接口视图

@dataclass
class MappingView:
    id: str
    mapping: Mapping
    decision: dict | None

    @property
    def accepted(self) -> bool:
        return bool(self.decision) and self.decision["action"] == "accept"


@dataclass
class DiffView:
    key: str
    fact: DiffFact
    evidence_ids: list[str]
    judgement: dict | None  # 示例判断；模型接入后换成真实判断
    decision: dict | None

    @property
    def kind_text(self) -> str:
        return KIND_TEXT.get(self.fact.kind, self.fact.kind)

    @property
    def final_verdict(self) -> str | None:
        if not self.decision:
            return None
        if self.decision["action"] == "confirm":
            return self.judgement["verdict"] if self.judgement else None
        return self.decision.get("verdict")

    @property
    def final_category(self) -> str:
        if self.decision and self.decision["action"] != "confirm" and self.decision.get("category"):
            return self.decision["category"]
        return (self.judgement or {}).get("category") or "未分类"

    @property
    def can_confirm(self) -> bool:
        return bool(self.judgement) and self.judgement["verdict"] != T_UNSURE


@dataclass
class ItemView:
    raw: dict
    run: Run
    calls: list[dict]
    evidence: dict[str, str]
    short_circuit: str | None
    short_note: str
    noise: list[DiffFact]
    first_pass: list[DiffFact]
    mappings: list[MappingView] = field(default_factory=list)
    mapping_stage: str = "none"  # none：不需要映射；pending：还有映射没处理；done：映射处理完，已重比
    rejected_mappings: list[tuple[Mapping, str]] = field(default_factory=list)
    diffs: list[DiffView] = field(default_factory=list)
    verdict: str = V_PENDING
    verdict_note: str = ""

    @property
    def id(self) -> str:
        return self.raw["item"]["id"]

    @property
    def item(self) -> dict:
        return self.raw["item"]

    @property
    def has_samples(self) -> bool:
        return self.id in samples.TRIAGE or self.id in samples.MAPPINGS

    @property
    def decisions_total(self) -> int:
        return len(self.mappings) + len(self.diffs)

    @property
    def decisions_done(self) -> int:
        return sum(1 for m in self.mappings if m.decision) + sum(1 for d in self.diffs if d.decision)

    @property
    def registry(self) -> list[RegistryEntry]:
        return [e for e in self.run.registry if e.item_id == self.id]

    @property
    def has_query(self) -> bool:
        return bool((self.item["new"].get("sample") or {}).get("query"))

    def body(self, label: str) -> Any:
        return (self.run.calls.get(self.id, {}).get(label) or {}).get("body")

    def highlights(self) -> tuple[set[str], set[str], set[str], set[str]]:
        """返回 (旧侧整块, 旧侧只标键, 新侧整块, 新侧只标键) 要高亮的通配路径。"""
        facts = [d.fact for d in self.diffs] if self.mapping_stage == "done" else self.first_pass
        accepted = sorted((m.mapping for m in self.mappings if m.accepted), key=lambda m: -len(m.old or ""))

        def to_new(path: str) -> str:
            for m in accepted:
                if path == m.old or path.startswith(m.old + ".") or path.startswith(m.old + "["):
                    return m.new + path[len(m.old):]
            return path

        old_block, old_key, new_block, new_key = set(), set(), set(), set()
        for f in facts:
            if f.path == "$":
                continue
            if f.kind == "renamed":
                old_key.add(f.path)
                new_key.add(f.new_path or "")
            elif f.kind == "missing":
                old_block.add(f.path)
            elif f.kind == "added":
                new_block.add(to_new(f.path))
            else:
                old_block.add(f.path)
                new_block.add(to_new(f.path))
        return old_block, old_key, new_block, new_key


def build_item(run: Run, raw: dict, state: ReviewState) -> ItemView:
    item_id = raw["item"]["id"]
    calls = list(run.calls.get(item_id, {}).values())
    view = ItemView(raw, run, calls, raw.get("evidence", {}), raw.get("short_circuit"), raw.get("verdict_note", ""),
                    [_fact(d) for d in raw.get("noise", [])], [_fact(d) for d in raw.get("first_pass", [])])

    if view.short_circuit:
        view.verdict, view.verdict_note = V_GAP, view.short_note
        return view
    if not view.first_pass:
        view.verdict, view.verdict_note = V_CONSISTENT, "除噪声字段外没有差异"
        return view

    pair = [view.evidence.get("old#1"), view.evidence.get("new")]
    pair = [e for e in pair if e]
    facts = view.first_pass
    sample_maps = samples.MAPPINGS.get(item_id, [])
    if sample_maps:
        view.mappings = [MappingView(f"m{i}", m, state.mapping(item_id, f"m{i}"))
                         for i, m in enumerate(sample_maps, 1)]
        if any(m.decision is None for m in view.mappings):
            view.mapping_stage = "pending"
        else:
            view.mapping_stage = "done"
            accepted = [m.mapping for m in view.mappings if m.accepted]
            if accepted:
                old1, old2, new = view.body("old#1"), view.body("old#2"), view.body("new")
                cmp = compare(old1, old2, new, accepted)
                status = [f for f in view.first_pass if f.kind == "status"]
                facts = status + (cmp.after_mapping or [])
                view.rejected_mappings = cmp.rejected_mappings

    if view.mapping_stage != "pending":
        first_by_key = {diff_key(f): f for f in view.first_pass}
        triage = samples.TRIAGE.get(item_id, {})
        for f in facts:
            key = diff_key(f)
            known = first_by_key.get(key)
            ev = (known.evidence_ids if known and known.evidence_ids else pair)
            if known and not f.id:
                f.id = known.id
            view.diffs.append(DiffView(key, f, ev, triage.get(key), state.triage(item_id, key)))

    if view.mapping_stage == "pending":
        left = sum(1 for m in view.mappings if m.decision is None)
        view.verdict, view.verdict_note = V_PENDING, f"还有 {left} 条字段映射待确认"
    elif any(d.decision is None for d in view.diffs):
        left = sum(1 for d in view.diffs if d.decision is None)
        view.verdict, view.verdict_note = V_PENDING, f"还有 {left} 条差异待确认"
    else:
        verdicts = [d.final_verdict for d in view.diffs]
        if V_DEFECT in verdicts:
            n = len({d.final_category for d in view.diffs if d.final_verdict == V_DEFECT})
            view.verdict, view.verdict_note = V_DEFECT, f"{n} 类问题"
        elif V_EXPECTED in verdicts:
            view.verdict, view.verdict_note = V_EXPECTED, "差异都已登记或确认为预期"
        else:
            view.verdict, view.verdict_note = V_CONSISTENT, "差异都确认为噪声"
    return view


def build_all(run: Run) -> list[ItemView]:
    state = ReviewState(run.dir)
    return [build_item(run, raw, state) for raw in run.items]


# ---------------------------------------------------------------- 验收报告

def _findings(view: ItemView) -> list[tuple[str, str, list[DiffView]]]:
    """按 (结论, 类别) 分组，噪声不进报告。"""
    groups: dict[tuple[str, str], list[DiffView]] = {}
    for d in view.diffs:
        v = d.final_verdict
        if v in (V_DEFECT, V_EXPECTED):
            groups.setdefault((v, d.final_category), []).append(d)
    order = {V_DEFECT: 0, V_EXPECTED: 1}
    return [(v, c, ds) for (v, c), ds in sorted(groups.items(), key=lambda kv: order[kv[0][0]])]


def _review_text(d: DiffView) -> str:
    dec = d.decision or {}
    if dec.get("action") == "confirm":
        return "示例判断（非模型输出），人工已确认"
    if dec.get("action") == "override":
        return f"示例判断为“{d.judgement['verdict'] if d.judgement else ''}”，人工推翻：{dec.get('reason', '')}"
    return f"人工判断：{dec.get('reason', '')}"


def report_data(run: Run, views: list[ItemView]) -> dict:
    done = [v for v in views if v.verdict != V_PENDING]
    pending = [v for v in views if v.verdict == V_PENDING]
    return {"done": done, "pending": pending, "findings": {v.id: _findings(v) for v in done}}


def _md(text: Any) -> str:
    return ("null" if text is None else str(text)).replace("|", "\\|").replace("\n", " ")


def report_markdown(run: Run, views: list[ItemView]) -> str:
    data = report_data(run, views)
    ev = run.evidence
    lines = [f"# 验收报告（原型预览）{run.id}", ""]
    lines.append(f"- 生成时间：{now_iso()}")
    lines.append(f"- 对象：{run.meta.get('target', '')}")
    lines.append(f"- 代码版本：{run.version}")
    lines.append("- 说明：原型阶段模型还没接入，报告里的“示例判断”是手写的演示数据，不是模型输出。")
    lines.append(f"- 进度：{len(data['done'])} / {len(views)} 个接口确认完毕；没确认完的接口不进报告。")
    lines.append("")
    lines.append("| 编号 | 新接口 | 结论 | 说明 |")
    lines.append("| --- | --- | --- | --- |")
    for v in views:
        lines.append(f"| {v.id} | {v.item['new']['method']} {v.item['new']['path']} | {v.verdict} | {_md(v.verdict_note)} |")
    lines.append("")
    for v in data["done"]:
        fs = data["findings"][v.id]
        n_def = sum(1 for verdict, _, _ in fs if verdict == V_DEFECT)
        suffix = f"（{n_def} 条）" if n_def else ""
        lines.append(f"### {v.id}  {v.item['new']['method']} {v.item['new']['path']}  结论：{v.verdict}{suffix}")
        if v.short_circuit:
            for label, ev_id in v.evidence.items():
                lines.append(f"- 运行证据 {ev_id}：{ev.get(ev_id, {}).get('locator', label)}")
            lines.append(f"- {v.short_note}")
        for i, (verdict, category, ds) in enumerate(fs, 1):
            lines.append(f"{i}. {category}（{verdict}）")
            for ev_id in sorted({e for d in ds for e in d.evidence_ids}, key=lambda s: int(s.split("-")[1])):
                lines.append(f"   - 运行证据 {ev_id}：{ev.get(ev_id, {}).get('locator', '')}")
            for d in ds:
                path = f"{d.fact.path} → {d.fact.new_path}" if d.fact.new_path else d.fact.path
                lines.append(f"   - 差异 {path}（{d.kind_text}）：{_review_text(d)}")
        lines.append("")
    if data["pending"]:
        lines.append("## 还没确认完的接口（不进报告）")
        lines.append("")
        for v in data["pending"]:
            lines.append(f"- {v.id} {v.item['new']['method']} {v.item['new']['path']}：{v.verdict_note}")
        lines.append("")
    return "\n".join(lines)
