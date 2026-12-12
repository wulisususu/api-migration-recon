"""比较器：按 JSON 路径逐字段比较，输出差异事实。

- 五种原始差异：missing（旧有新无）、added（新有旧无）、type、value、status。
- 数组元素都带 id 时按 id 对齐，否则按下标对齐。
- 同一通配路径（如 $.data.list[*].price）上的差异合并成一条，附次数和前 3 个例子。
- 确认后的映射把一对 missing/added 变成一条 renamed，再按映射重比一遍，找出改名字段内部的差异。
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from typing import Any

MAX_TEXT = 200
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TOKEN = re.compile(r'\.([A-Za-z_][A-Za-z0-9_]*)|\[\*\]|\[("(?:[^"\\]|\\.)*")\]')


def json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def key_path(base: str, key: str) -> str:
    if _IDENT.fullmatch(key):
        return f"{base}.{key}"
    return f"{base}[{json.dumps(key, ensure_ascii=False)}]"


def parse_path(path: str) -> list[str | None]:
    """'$.data.list[*].price' -> ['data', 'list', None, 'price']，None 表示 [*]。"""
    if not path.startswith("$"):
        raise ValueError(f"路径必须以 $ 开头：{path}")
    tokens: list[str | None] = []
    pos = 1
    while pos < len(path):
        m = _TOKEN.match(path, pos)
        if not m:
            raise ValueError(f"看不懂的路径：{path}")
        if m.group(1) is not None:
            tokens.append(m.group(1))
        elif m.group(2) is not None:
            tokens.append(json.loads(m.group(2)))
        else:
            tokens.append(None)
        pos = m.end()
    return tokens


def format_path(tokens: list[str | None]) -> str:
    out = "$"
    for t in tokens:
        out = out + "[*]" if t is None else key_path(out, t)
    return out


def shorten(value: Any) -> Any:
    """样例值截断：长字符串取前 200 字符，对象和数组转成截断后的 JSON 文本。"""
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + "…"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
        return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "…"
    return value


@dataclass
class RawDiff:
    path: str  # 通配路径
    at: str  # 具体位置，如 $.data.list[3].price 或 $.data[id=7]
    kind: str
    old: Any
    new: Any


@dataclass
class DiffFact:
    path: str
    kind: str  # missing | added | type | value | status | renamed
    old: Any = None
    new: Any = None
    count: int = 1
    examples: list[dict] = field(default_factory=list)
    new_path: str | None = None  # 只有 renamed 才有
    id: str = ""
    evidence_ids: list[str] = field(default_factory=list)

    def key(self) -> tuple[str, str]:
        return (self.path, self.kind)

    def to_dict(self) -> dict:
        d = {"id": self.id, "path": self.path, "kind": self.kind, "old": self.old, "new": self.new,
             "count": self.count, "examples": self.examples, "evidence_ids": self.evidence_ids}
        if self.new_path is not None:
            d["new_path"] = self.new_path
        return d


def _hashable_id(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _id_alignable(a: list, b: list) -> bool:
    if not a or not b:
        return False
    for arr in (a, b):
        if not all(isinstance(x, dict) and "id" in x for x in arr):
            return False
        ids = [_hashable_id(x["id"]) for x in arr]
        if len(set(ids)) != len(ids):
            return False
    return True


def diff_values(old: Any, new: Any, path: str = "$", at: str = "$", out: list[RawDiff] | None = None) -> list[RawDiff]:
    if out is None:
        out = []
    t_old, t_new = json_type(old), json_type(new)
    if t_old != t_new:
        kind = "value" if "null" in (t_old, t_new) else "type"
        out.append(RawDiff(path, at, kind, old, new))
        return out
    if t_old == "object":
        for k in old:
            if k not in new:
                out.append(RawDiff(key_path(path, k), key_path(at, k), "missing", old[k], None))
        for k in new:
            if k not in old:
                out.append(RawDiff(key_path(path, k), key_path(at, k), "added", None, new[k]))
        for k in old:
            if k in new:
                diff_values(old[k], new[k], key_path(path, k), key_path(at, k), out)
    elif t_old == "array":
        wild = path + "[*]"
        if _id_alignable(old, new):
            old_by = {_hashable_id(x["id"]): x for x in old}
            new_by = {_hashable_id(x["id"]): x for x in new}
            for k, x in old_by.items():
                if k not in new_by:
                    out.append(RawDiff(wild, f"{at}[id={x['id']}]", "missing", x, None))
            for k, x in new_by.items():
                if k not in old_by:
                    out.append(RawDiff(wild, f"{at}[id={x['id']}]", "added", None, x))
            for k, x in old_by.items():
                if k in new_by:
                    diff_values(x, new_by[k], wild, f"{at}[id={x['id']}]", out)
        else:
            n = min(len(old), len(new))
            for i in range(n):
                diff_values(old[i], new[i], wild, f"{at}[{i}]", out)
            for i in range(n, len(old)):
                out.append(RawDiff(wild, f"{at}[{i}]", "missing", old[i], None))
            for i in range(n, len(new)):
                out.append(RawDiff(wild, f"{at}[{i}]", "added", None, new[i]))
    elif old != new:
        out.append(RawDiff(path, at, "value", old, new))
    return out


def group(raws: list[RawDiff]) -> list[DiffFact]:
    facts: dict[tuple[str, str], DiffFact] = {}
    for r in raws:
        f = facts.get((r.path, r.kind))
        if f is None:
            f = facts[(r.path, r.kind)] = DiffFact(r.path, r.kind, shorten(r.old), shorten(r.new), 0, [])
        f.count += 1
        if len(f.examples) < 3:
            f.examples.append({"at": r.at, "old": shorten(r.old), "new": shorten(r.new)})
    return list(facts.values())


def is_noise(path: str, noise: set[str] | list[str]) -> bool:
    return any(path == n or path.startswith(n + ".") or path.startswith(n + "[") for n in noise)


def noise_facts(old1: Any, old2: Any) -> list[DiffFact]:
    """同一请求调两次旧接口，两次就不一致的字段算噪声。"""
    return group(diff_values(old1, old2))


@dataclass
class Mapping:
    old: str | None
    new: str | None
    relation: str  # 改名、类型变化、格式变化、拆分、合并、删除
    source: str = "model"  # model | answers | registry
    registry_id: str | None = None
    confidence: float | None = None
    rationale: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class MappingResult:
    body: Any
    renamed: list[DiffFact]
    rejected: list[tuple[Mapping, str]]


def _rename_in(obj: Any, parent: list[str | None], old_key: str, new_key: str) -> int:
    if not parent:
        if isinstance(obj, dict) and new_key in obj and old_key not in obj:
            obj[old_key] = obj.pop(new_key)
            return 1
        return 0
    head, rest = parent[0], parent[1:]
    if head is None:
        return sum(_rename_in(x, rest, old_key, new_key) for x in obj) if isinstance(obj, list) else 0
    if isinstance(obj, dict) and head in obj:
        return _rename_in(obj[head], rest, old_key, new_key)
    return 0


def apply_mappings(new_body: Any, mappings: list[Mapping], first_pass: list[DiffFact]) -> MappingResult:
    """把新响应里的字段按映射改回旧名字，返回改写后的新响应和 renamed 差异。

    只接受第一遍差异里出现过的路径：旧路径必须是 missing，新路径必须是 added。
    MVP 只支持同一层级内的改名（父路径相同），拆分、合并留给差异定性去说明。
    """
    missing = {f.path for f in first_pass if f.kind == "missing"}
    added = {f.path for f in first_pass if f.kind == "added"}
    body = copy.deepcopy(new_body)
    renamed: list[DiffFact] = []
    rejected: list[tuple[Mapping, str]] = []
    # 类型变化、格式变化这类新旧路径相同的映射不需要改写；删除（新路径为 null）也不改写
    pending = [m for m in mappings if m.old and m.new and m.old != m.new]
    pending.sort(key=lambda m: len(parse_path(m.new)))
    rewrites: list[tuple[str, str]] = []  # 已执行的 (新前缀, 旧前缀)

    for m in pending:
        new_path = m.new
        for new_prefix, old_prefix in rewrites:  # 父级已经改回旧名字时，子路径跟着换
            if new_path.startswith(new_prefix + ".") or new_path.startswith(new_prefix + "["):
                new_path = old_prefix + new_path[len(new_prefix):]
        if m.old not in missing:
            rejected.append((m, f"旧路径 {m.old} 不在第一遍的“旧有新无”差异里"))
            continue
        if m.new not in added and new_path not in added:
            rejected.append((m, f"新路径 {m.new} 不在第一遍的“新有旧无”差异里"))
            continue
        old_tokens, new_tokens = parse_path(m.old), parse_path(new_path)
        if old_tokens[:-1] != new_tokens[:-1] or old_tokens[-1] is None or new_tokens[-1] is None:
            rejected.append((m, "暂不支持跨层级的映射"))
            continue
        count = _rename_in(body, old_tokens[:-1], old_tokens[-1], new_tokens[-1])
        if count == 0:
            rejected.append((m, "新响应里找不到这个字段"))
            continue
        rewrites.append((m.new, m.old))
        renamed.append(DiffFact(m.old, "renamed", None, None, count,
                                [{"at": m.old, "old": m.old, "new": m.new}], new_path=m.new))
    return MappingResult(body, renamed, rejected)


@dataclass
class Comparison:
    noise: list[DiffFact]
    first_pass: list[DiffFact]
    after_mapping: list[DiffFact] | None = None
    rejected_mappings: list[tuple[Mapping, str]] = field(default_factory=list)


def compare(old1: Any, old2: Any | None, new: Any, mappings: list[Mapping] | None = None) -> Comparison:
    noise = noise_facts(old1, old2) if old2 is not None else []
    noise_paths = {f.path for f in noise}
    first = [f for f in group(diff_values(old1, new)) if not is_noise(f.path, noise_paths)]
    result = Comparison(noise, first)
    if mappings:
        mapped = apply_mappings(new, mappings, first)
        again = [f for f in group(diff_values(old1, mapped.body)) if not is_noise(f.path, noise_paths)]
        result.after_mapping = mapped.renamed + again
        result.rejected_mappings = mapped.rejected
    return result
