"""示例系统的装配、自检（T0）和埋点核对。

- seeded：仓库里的新服务原样运行，也就是“迁移完、带着问题”的版本。
- clean：把 demo/clean/ 里的正常版覆盖到新服务的临时副本上，新库用补全的建表脚本；仓库里的文件不动。

新旧服务都在本进程里运行（httpx 的 WSGI 传输层和 FastAPI 的 TestClient），不占端口，
在线 Demo 也因此只需要一个容器。
"""
from __future__ import annotations

import importlib
import shutil
import sys
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import yaml
from fastapi.testclient import TestClient

import demo
from demo import seed
from demo.old_service.app import create_app as create_old_app

from .checklist import load_checklist, load_registry
from .compare import Mapping
from .pipeline import ItemResult, facts_report, run_checklist
from .records import code_version, write_record
from .runner import Runner
from .store import RunStore

CST = timezone(timedelta(hours=8))
DEMO_DIR = Path(demo.__file__).resolve().parent
OLD_SCHEMA = DEMO_DIR / "old_service" / "schema.sql"
NEW_SERVICE_DIR = DEMO_DIR / "new_service"
CLEAN_DIR = DEMO_DIR / "clean"
CHECKLIST = DEMO_DIR / "checklist.csv"
REGISTRY = DEMO_DIR / "registry.csv"
EXPECTED_NOISE = {"$.traceId", "$.serverTime"}


class DemoEnv:
    def __init__(self, variant: str = "seeded", sandbox: bool = False) -> None:
        if variant not in ("seeded", "clean"):
            raise ValueError("variant 只能是 seeded 或 clean")
        self.variant = variant
        self.sandbox = sandbox
        self._pkg: str | None = None
        self._sys_path: str | None = None

    def __enter__(self) -> "DemoEnv":
        self.tmp = Path(tempfile.mkdtemp(prefix="recon-demo-"))
        if self.variant == "clean":
            self._pkg = f"new_service_clean_{uuid.uuid4().hex[:8]}"
            pkg_root = self.tmp / "pkgs"
            target = pkg_root / self._pkg
            shutil.copytree(NEW_SERVICE_DIR, target, ignore=shutil.ignore_patterns("__pycache__"))
            for f in (CLEAN_DIR / "routes").glob("*.py"):
                shutil.copy(f, target / "routes" / f.name)
            shutil.copy(CLEAN_DIR / "migrations" / "001_init.sql", target / "migrations" / "001_init.sql")
            self._sys_path = str(pkg_root)
            sys.path.insert(0, self._sys_path)
            main = importlib.import_module(f"{self._pkg}.main")
            self.new_source = target
        else:
            from demo.new_service import main
            self.new_source = NEW_SERVICE_DIR

        self.snapshot = self.tmp / "snapshot"
        self.work = self.tmp / "work"
        self.work.mkdir(parents=True)
        self.old_tables = seed.build(self.snapshot / "old.db", OLD_SCHEMA)
        self.new_tables = seed.build(self.snapshot / "new.db", self.new_source / "migrations" / "001_init.sql")
        for side in ("old", "new"):
            self.reset(side)
        self.old_app = create_old_app(str(self.work / "old.db"))
        self.new_app = main.create_app(str(self.work / "new.db"))
        self.old_client = httpx.Client(transport=httpx.WSGITransport(app=self.old_app), base_url="http://old.demo")
        self.new_client = TestClient(self.new_app, base_url="http://new.demo", raise_server_exceptions=False)
        return self

    def reset(self, side: str) -> None:
        shutil.copyfile(self.snapshot / f"{side}.db", self.work / f"{side}.db")

    def runner(self) -> Runner:
        return Runner(self.old_client, self.new_client, sandbox=self.sandbox, reset=self.reset)

    def __exit__(self, *_exc) -> None:
        self.old_client.close()
        self.new_client.close()
        if self._pkg:
            for name in [m for m in sys.modules if m == self._pkg or m.startswith(self._pkg + ".")]:
                del sys.modules[name]
        if self._sys_path and self._sys_path in sys.path:
            sys.path.remove(self._sys_path)
        shutil.rmtree(self.tmp, ignore_errors=True)


def _meta(store: RunStore, variant: str, sandbox: bool) -> dict:
    return {
        "run_id": store.run_id,
        "started_at": datetime.now(CST).isoformat(timespec="seconds"),
        "target": f"内置示例（{'正常版' if variant == 'clean' else '带问题的版本'}）",
        "variant": variant,
        "sandbox": sandbox,
        "model": "未调用（纯本地）",
        "code_version": code_version(),
    }


def _save_run(store: RunStore, meta: dict, results: list[ItemResult]) -> None:
    store.write_json("run.json", meta)
    store.write_json("items.json", [r.to_dict() for r in results])
    store.write_text("report.md", facts_report(results, meta, load_registry(REGISTRY)))
    store.flush()


def demo_run(out_root: Path, variant: str = "seeded", sandbox: bool = False) -> tuple[RunStore, list[ItemResult]]:
    items = load_checklist(CHECKLIST)
    store = RunStore(out_root)
    with DemoEnv(variant, sandbox) as env:
        results = run_checklist(items, env.runner(), store)
    _save_run(store, _meta(store, variant, sandbox), results)
    return store, results


# ---------------------------------------------------------------- T0 自检

def selfcheck(out_root: Path, record: bool = True) -> tuple[bool, list[dict], list[Path]]:
    items = load_checklist(CHECKLIST)
    store = RunStore(out_root)
    with DemoEnv("clean", sandbox=True) as env:
        results = run_checklist(items, env.runner(), store)
        new_tables = env.new_tables
    meta = _meta(store, "clean", True)
    _save_run(store, meta, results)

    rows = []
    for r in results:
        problems = []
        if r.short_circuit:
            problems.append(f"短路：{r.short_circuit}")
        bad = [c.label for c in r.run.calls if not c.ok]
        if bad:
            problems.append("调用未成功：" + "、".join(bad))
        if r.diffs:
            problems.append(f"{len(r.diffs)} 条非噪声差异：" + "、".join(f"{f.path}（{f.kind}）" for f in r.diffs))
        noise = {f.path for f in r.noise}
        if noise != EXPECTED_NOISE:
            problems.append(f"噪声字段不符：{sorted(noise)}")
        rows.append({
            "id": r.item.id,
            "new": f"{r.item.new.method} {r.item.new.path}",
            "status": {c.label: c.status for c in r.run.calls},
            "noise": sorted(noise),
            "diffs": len(r.diffs),
            "passed": not problems,
            "problems": problems,
        })
    passed = all(row["passed"] for row in rows)

    paths: list[Path] = []
    if record:
        payload = {
            "code": "T0",
            "title": "示例系统零差异自检",
            "captured_at": meta["started_at"],
            "passed": passed,
            "run_id": store.run_id,
            "code_version": meta["code_version"],
            "setup": {"variant": "clean", "sandbox": True, "new_tables": new_tables},
            "criteria": ["15 个接口的旧#1、旧#2、新三次调用都返回 2xx",
                         "扣掉噪声字段后零差异",
                         "每个接口检出的噪声字段恰好是 $.traceId 和 $.serverTime"],
            "model_calls": 0,
            "items": rows,
        }
        paths = list(write_record("T0", payload, _t0_markdown(payload)))
    return passed, rows, paths


def _t0_markdown(p: dict) -> str:
    cv = p["code_version"]
    version = cv["commit"] or "未提交"
    lines = [
        "# 测试记录 T0 · 示例系统零差异自检",
        "",
        f"- 时间（北京时间）：{p['captured_at']}",
        f"- 结果：**{'通过' if p['passed'] else '未通过'}**",
        f"- 代码版本：{version}；源码指纹 `{cv['fingerprint'][:16]}…`（完整值见同名 JSON）",
        f"- 运行编号：{p['run_id']}（明细在 runs/ 下，不进仓库）",
        "- 设置：新服务有问题的路由全部换成 demo/clean 里的正常版（覆盖在临时副本上，仓库文件不动）；"
        "新库用补全的建表脚本；开沙箱，写接口 A8 也执行，每次写调用前把库恢复到快照。",
        "- 判定标准：" + "；".join(p["criteria"]) + "。",
        "- 模型调用：0 次，这条记录不涉及模型。",
        "",
        "| 编号 | 新接口 | 旧#1 | 旧#2 | 新 | 噪声字段 | 非噪声差异 | 结果 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in p["items"]:
        s = row["status"]
        lines.append(f"| {row['id']} | {row['new']} | {s.get('old#1')} | {s.get('old#2')} | {s.get('new')} | "
                     f"{'、'.join(row['noise'])} | {row['diffs']} | {'通过' if row['passed'] else '未通过'} |")
    failed = [row for row in p["items"] if not row["passed"]]
    if failed:
        lines += ["", "## 未通过的接口", ""]
        for row in failed:
            lines.append(f"- {row['id']}：" + "；".join(row["problems"]))
    lines += [
        "",
        "## 这条记录说明什么",
        "",
        "所有埋点都换成正常版之后，新旧两边除了每次调用都会变的 traceId 和 serverTime 之外完全一致，"
        "说明示例系统里没有埋点之外的意外差异；同时也验证了双调用降噪能把这两个字段识别出来，不会报成差异。",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- 埋点核对

def _expected_set(entries: list[dict]) -> set[tuple]:
    return {(e["path"], e["kind"], e.get("new_path")) for e in entries or []}


def _actual_set(facts) -> set[tuple]:
    return {(f.path, f.kind, f.new_path) for f in facts}


def verify(answers_path: Path, out_root: Path) -> tuple[bool, list[dict], RunStore]:
    answers = yaml.safe_load(Path(answers_path).read_text(encoding="utf-8"))
    expected_items: dict = answers["items"]
    items = [i for i in load_checklist(CHECKLIST) if i.id in expected_items]

    def mappings_for(item, _first_pass):
        return [Mapping(m["old"], m["new"], m["relation"], source="answers")
                for m in expected_items[item.id].get("mappings") or []]

    store = RunStore(out_root)
    with DemoEnv("seeded", sandbox=False) as env:
        results = run_checklist(items, env.runner(), store, mappings_for)
    sandbox_ids = {k for k, v in expected_items.items() if v.get("runtime_sandbox")}
    sandbox_results = {}
    if sandbox_ids:
        with DemoEnv("seeded", sandbox=True) as env:
            for r in run_checklist([i for i in items if i.id in sandbox_ids], env.runner(), store, mappings_for):
                sandbox_results[r.item.id] = r
    meta = _meta(store, "seeded", False)
    meta["answers"] = str(answers_path)
    _save_run(store, meta, results + list(sandbox_results.values()))

    noise_expected = set(answers.get("noise_paths") or EXPECTED_NOISE)
    rows = []
    for r in results:
        rows.append(_check_item(r, expected_items[r.item.id]["runtime"], noise_expected, "默认"))
        if r.item.id in sandbox_results:
            rows.append(_check_item(sandbox_results[r.item.id], expected_items[r.item.id]["runtime_sandbox"],
                                    noise_expected, "沙箱"))
    passed = all(row["passed"] for row in rows)
    store.write_json("verify.json", {"passed": passed, "answers": str(answers_path), "rows": rows})
    return passed, rows, store


def _check_item(r: ItemResult, exp: dict, noise_expected: set[str], mode: str) -> dict:
    problems = []
    exp_short = exp.get("short_circuit")
    if (exp_short or None) != r.short_circuit:
        problems.append(f"短路应为 {exp_short}，实际 {r.short_circuit}")
    if exp.get("new_status") is not None and r.run.new.status != exp["new_status"]:
        problems.append(f"新接口状态码应为 {exp['new_status']}，实际 {r.run.new.status}")
    if not r.short_circuit:
        noise = {f.path for f in r.noise}
        if noise != noise_expected:
            problems.append(f"噪声字段应为 {sorted(noise_expected)}，实际 {sorted(noise)}")
        for label, expected, actual in (
            ("第一遍", _expected_set(exp.get("first_pass")), _actual_set(r.first_pass)),
            ("映射后", _expected_set(exp.get("after_mapping", exp.get("first_pass"))),
             _actual_set(r.after_mapping if r.after_mapping is not None else r.first_pass)),
        ):
            if expected != actual:
                if actual - expected:
                    problems.append(f"{label}多出：{sorted(actual - expected, key=str)}")
                if expected - actual:
                    problems.append(f"{label}缺少：{sorted(expected - actual, key=str)}")
        if r.rejected_mappings:
            problems.append("标准映射被拒绝：" + "；".join(f"{m.old}→{m.new}：{why}" for m, why in r.rejected_mappings))
    return {"id": r.item.id, "mode": mode, "passed": not problems, "problems": problems}


# ---------------------------------------------------------------- 手动调试用的端口服务

def serve(variant: str = "seeded", old_port: int = 5001, new_port: int = 5002) -> None:
    import uvicorn
    from werkzeug.serving import make_server

    with DemoEnv(variant, sandbox=False) as env:
        old_server = make_server("127.0.0.1", old_port, env.old_app, threaded=True)
        thread = threading.Thread(target=old_server.serve_forever, daemon=True)
        thread.start()
        label = "正常版" if variant == "clean" else "带问题的版本"
        print(f"示例旧服务：http://127.0.0.1:{old_port}/api/branches")
        print(f"示例新服务（{label}）：http://127.0.0.1:{new_port}/v2/branches   接口文档：/docs")
        print("Ctrl+C 停止；库在临时目录里，停止后自动删除。")
        try:
            uvicorn.run(env.new_app, host="127.0.0.1", port=new_port, log_level="warning")
        finally:
            old_server.shutdown()
