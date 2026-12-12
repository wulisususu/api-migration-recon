"""按处理顺序串起清单、运行器和比较器，给出每个接口的暂定结论，并写出事实报告。

第 1 周还没有代码扫描和模型判断：有差异的接口标为“待判断”，404 先按“缺口”处理，
等第 2 周代码扫描确认路由确实不存在后，再按汇总规则 1 改判为“清单与实际不符”。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .checklist import ChecklistItem, RegistryEntry
from .compare import DiffFact, Mapping, compare
from .runner import SHORT_REASON_TEXT, ItemRun, Runner
from .store import RunStore

VERDICT_CONSISTENT = "一致"
VERDICT_EXPECTED = "预期差异"
VERDICT_DEFECT = "疑似缺陷"
VERDICT_GAP = "缺口"
VERDICT_MISMATCH = "清单与实际不符"
VERDICT_PENDING = "待判断"


@dataclass
class ItemResult:
    item: ChecklistItem
    run: ItemRun
    short_circuit: str | None
    noise: list[DiffFact] = field(default_factory=list)
    first_pass: list[DiffFact] = field(default_factory=list)
    after_mapping: list[DiffFact] | None = None
    rejected_mappings: list = field(default_factory=list)
    evidence: dict[str, str] = field(default_factory=dict)  # 调用标签 -> 证据 id
    verdict: str = VERDICT_PENDING
    verdict_note: str = ""

    @property
    def diffs(self) -> list[DiffFact]:
        return self.after_mapping if self.after_mapping is not None else self.first_pass

    def to_dict(self) -> dict:
        return {
            "item": self.item.to_dict(),
            "short_circuit": self.short_circuit,
            "verdict": self.verdict,
            "verdict_note": self.verdict_note,
            "status": {c.label: c.status for c in self.run.calls},
            "noise": [f.to_dict() for f in self.noise],
            "first_pass": [f.to_dict() for f in self.first_pass],
            "after_mapping": None if self.after_mapping is None else [f.to_dict() for f in self.after_mapping],
            "rejected_mappings": [{"mapping": m.to_dict(), "reason": r} for m, r in self.rejected_mappings],
            "evidence": self.evidence,
        }


MappingProvider = Callable[[ChecklistItem, list[DiffFact]], list[Mapping]]


def _status_fact(result: ItemResult) -> DiffFact | None:
    old, new = result.run.old1, result.run.new
    if old.status != new.status:
        return DiffFact("$", "status", old.status, new.status, 1,
                        [{"at": "HTTP 状态码", "old": old.status, "new": new.status}])
    return None


def run_item(item: ChecklistItem, runner: Runner, store: RunStore, mappings_for: MappingProvider | None = None) -> ItemResult:
    store.add_evidence(item.id, "checklist", f"清单第 {item.row} 行", item.raw)
    run = runner.run_item(item)
    result = ItemResult(item, run, run.short_circuit)
    for call in run.calls:
        result.evidence[call.label] = store.add_call(item.id, call)
    pair = [result.evidence["old#1"], result.evidence["new"]]

    if run.short_circuit:
        result.verdict = VERDICT_GAP
        result.verdict_note = SHORT_REASON_TEXT[run.short_circuit]
        return result

    old1, old2, new = run.old1, run.old2, run.new
    if old1.body_is_json and new.body_is_json:
        cmp = compare(old1.body, old2.body if (old2 and old2.body_is_json) else None, new.body)
        result.noise, result.first_pass = cmp.noise, cmp.first_pass
        if mappings_for is not None and cmp.first_pass:
            mappings = mappings_for(item, cmp.first_pass)
            if mappings:
                cmp = compare(old1.body, old2.body if (old2 and old2.body_is_json) else None, new.body, mappings)
                result.after_mapping, result.rejected_mappings = cmp.after_mapping, cmp.rejected_mappings
    elif old1.body != new.body:
        result.first_pass = [DiffFact("$", "value", "（非 JSON 响应）", "（非 JSON 响应）", 1, [])]

    status = _status_fact(result)
    if status:
        result.first_pass.insert(0, status)
        if result.after_mapping is not None:
            result.after_mapping.insert(0, status)

    for fact in result.first_pass:
        store.add_diff(item.id, fact, pair)
    if result.after_mapping is not None:
        for fact in result.after_mapping:
            if not fact.id:
                store.add_diff(item.id, fact, pair)

    if not result.diffs:
        result.verdict = VERDICT_CONSISTENT
    else:
        result.verdict = VERDICT_PENDING
        result.verdict_note = f"{len(result.diffs)} 条差异待定性"
    return result


def run_checklist(items: list[ChecklistItem], runner: Runner, store: RunStore,
                  mappings_for: MappingProvider | None = None) -> list[ItemResult]:
    return [run_item(item, runner, store, mappings_for) for item in items]


KIND_TEXT = {"missing": "旧有新无", "added": "新有旧无", "type": "类型不同", "value": "取值不同",
             "status": "状态码不同", "renamed": "改名（已映射）"}


def _fmt(value) -> str:
    text = "null" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def facts_report(results: list[ItemResult], meta: dict, registry: list[RegistryEntry]) -> str:
    lines = [f"# 事实报告 {meta.get('run_id', '')}", ""]
    lines.append(f"- 时间：{meta.get('started_at', '')}")
    lines.append(f"- 对象：{meta.get('target', '')}")
    lines.append(f"- 沙箱：{'开' if meta.get('sandbox') else '关'}；模型判断：{meta.get('model', '未调用（纯本地）')}")
    lines.append("- 这份报告只列程序采集的事实；“待判断”的差异要经过模型定性和人工确认才会进验收报告。")
    lines.append("")
    lines.append("| 编号 | 新接口 | 暂定结论 | 说明 |")
    lines.append("| --- | --- | --- | --- |")
    for r in results:
        lines.append(f"| {r.item.id} | {r.item.new.method} {r.item.new.path} | {r.verdict} | {_fmt(r.verdict_note)} |")
    lines.append("")
    for r in results:
        lines.append(f"## {r.item.id}  {r.item.old.method} {r.item.old.path} → {r.item.new.method} {r.item.new.path}")
        lines.append("")
        lines.append(f"暂定结论：**{r.verdict}**" + (f"（{r.verdict_note}）" if r.verdict_note else ""))
        lines.append("")
        status = "，".join(f"{c.label} → {c.status if c.status is not None else ('已拦截' if c.blocked else c.error)}"
                          for c in r.run.calls)
        lines.append(f"- 调用：{status}")
        lines.append(f"- 证据：" + "，".join(f"{k} {v}" for k, v in r.evidence.items()))
        if r.noise:
            lines.append(f"- 噪声字段（两次调用旧接口就不一致）：" + "、".join(f"`{f.path}`" for f in r.noise))
        if r.diffs:
            lines.append("")
            lines.append("| 差异 | 路径 | 种类 | 旧 | 新 | 次数 |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            for f in r.diffs:
                path = f"`{f.path}` → `{f.new_path}`" if f.new_path else f"`{f.path}`"
                lines.append(f"| {f.id} | {path} | {KIND_TEXT.get(f.kind, f.kind)} | {_fmt(f.old)} | {_fmt(f.new)} | {f.count} |")
        regs = [e for e in registry if e.item_id == r.item.id]
        if regs:
            lines.append("")
            lines.append("登记表里的相关条目：" + "；".join(f"{e.id} {e.old_path} → {e.new_path}（{e.description}）" for e in regs))
        lines.append("")
    return "\n".join(lines)
