"""命令行入口。

    recon run --config recon.toml [--sandbox]     对自己的项目跑一次
    recon serve [--run runs/<run_id>]             打开本地确认页面（原型），默认用最近一次运行
    recon demo run [--clean] [--sandbox]          对内置示例跑一次
    recon demo selfcheck                          测试记录 T0：零差异自检
    recon demo verify --answers <文件>            埋点核对
    recon demo serve [--clean]                    在本机端口上启动示例新旧服务
"""
from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _print_results(results) -> None:
    width = max((len(r.item.new.path) for r in results), default=10)
    for r in results:
        note = f"  {r.verdict_note}" if r.verdict_note else ""
        print(f"  {r.item.id:<4} {r.item.new.method:<5} {r.item.new.path:<{width}}  {r.verdict}{note}")


def cmd_run(args: argparse.Namespace) -> int:
    import httpx

    from .checklist import load_checklist, load_registry
    from .config import ConfigError, load_config
    from .pipeline import facts_report, run_checklist
    from .records import code_version
    from .runner import Runner
    from .store import RunStore

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"配置有误：{exc}", file=sys.stderr)
        return 2
    sandbox = args.sandbox or cfg.sandbox
    items = load_checklist(cfg.checklist)
    registry = load_registry(cfg.registry)

    def reset(side: str) -> None:
        if not cfg.reset_command:
            raise RuntimeError("开了沙箱但没有配置 reset_command")
        subprocess.run(cfg.reset_command.replace("{side}", shlex.quote(side)), shell=True, check=True,
                       cwd=cfg.path.parent)

    store = RunStore(Path(args.out) if args.out else cfg.out_dir)
    with httpx.Client(base_url=cfg.old.base_url, timeout=cfg.timeout_s) as old, \
            httpx.Client(base_url=cfg.new.base_url, timeout=cfg.timeout_s) as new:
        runner = Runner(old, new, sandbox=sandbox, reset=reset if cfg.reset_command else None,
                        noise_gap_ms=cfg.noise_gap_ms)
        results = run_checklist(items, runner, store)
    meta = {"run_id": store.run_id, "started_at": datetime.now(CST).isoformat(timespec="seconds"),
            "target": f"{cfg.old.base_url} → {cfg.new.base_url}", "sandbox": sandbox,
            "model": "未调用（纯本地）", "code_version": code_version(), "config": str(cfg.path)}
    store.write_json("run.json", meta)
    store.write_json("items.json", [r.to_dict() for r in results])
    store.write_text("report.md", facts_report(results, meta, registry))
    store.flush()
    print(f"{store.run_id}：{len(results)} 个接口")
    _print_results(results)
    print(f"事实报告：{store.dir / 'report.md'}")
    return 0


def latest_run(runs_dir: Path) -> Path | None:
    """runs/ 下名字最大的一次完整运行（run-日期-序号 按字典序就是时间顺序）。"""
    if not runs_dir.is_dir():
        return None
    done = [p for p in runs_dir.glob("run-*") if (p / "items.json").exists()]
    return max(done, key=lambda p: p.name, default=None)


def cmd_serve(args: argparse.Namespace) -> int:
    import json

    import uvicorn

    from .web.app import create_app

    run_dir = Path(args.run) if args.run else latest_run(Path(args.runs))
    if run_dir is None or not (run_dir / "items.json").exists():
        print("找不到可以打开的运行记录。先跑一次：uv run recon demo run", file=sys.stderr)
        return 2
    registry = Path(args.registry) if args.registry else None
    if registry is None:
        meta_path = run_dir / "run.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        if "variant" in meta:  # 内置示例的运行，用示例的登记表
            registry = _project_root() / "demo" / "registry.csv"
    app = create_app(run_dir, registry)
    print(f"确认页面：http://{args.host}:{args.port}/   运行记录：{run_dir}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_demo_run(args: argparse.Namespace) -> int:
    from .demo_harness import demo_run

    store, results = demo_run(Path(args.out), "clean" if args.clean else "seeded", args.sandbox)
    print(f"{store.run_id}：内置示例（{'正常版' if args.clean else '带问题的版本'}），{len(results)} 个接口")
    _print_results(results)
    print(f"事实报告：{store.dir / 'report.md'}")
    return 0


def cmd_demo_selfcheck(args: argparse.Namespace) -> int:
    from .demo_harness import selfcheck

    passed, rows, paths = selfcheck(Path(args.out), record=not args.no_record)
    for row in rows:
        mark = "通过" if row["passed"] else "未通过：" + "；".join(row["problems"])
        print(f"  {row['id']:<4} {row['new']:<34} {mark}")
    print(f"T0 自检：{'通过' if passed else '未通过'}")
    for p in paths:
        print(f"测试记录：{p}")
    return 0 if passed else 1


def cmd_demo_verify(args: argparse.Namespace) -> int:
    from .demo_harness import verify

    passed, rows, store = verify(Path(args.answers), Path(args.out))
    for row in rows:
        mark = "通过" if row["passed"] else "未通过：" + "；".join(row["problems"])
        print(f"  {row['id']:<4} {row['mode']:<3} {mark}")
    print(f"埋点核对：{'通过' if passed else '未通过'}（明细：{store.dir / 'verify.json'}）")
    return 0 if passed else 1


def cmd_demo_serve(args: argparse.Namespace) -> int:
    from .demo_harness import serve

    serve("clean" if args.clean else "seeded", args.old_port, args.new_port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    default_out = str(_project_root() / "runs")
    parser = argparse.ArgumentParser(prog="recon", description="接口迁移验收对账助手")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="对自己的项目跑一次：导入清单、采集运行证据、比较差异")
    p_run.add_argument("--config", default="recon.toml", help="配置文件，默认 recon.toml")
    p_run.add_argument("--sandbox", action="store_true", help="开沙箱：允许执行清单里标明可写的写接口")
    p_run.add_argument("--out", help="输出目录，默认取配置里的 out_dir")
    p_run.set_defaults(func=cmd_run)

    p_serve = sub.add_parser("serve", help="打开本地确认页面（原型）：逐条确认差异，预览验收报告")
    p_serve.add_argument("--run", help="运行目录，如 runs/run-20261213-001；默认用最近一次运行")
    p_serve.add_argument("--runs", default=default_out, help="找最近一次运行时用的目录")
    p_serve.add_argument("--registry", help="预期变更登记表；内置示例的运行默认用 demo/registry.csv")
    p_serve.add_argument("--host", default="127.0.0.1", help="默认只监听本机")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.set_defaults(func=cmd_serve)

    p_demo = sub.add_parser("demo", help="内置示例系统")
    demo_sub = p_demo.add_subparsers(dest="demo_command", required=True)

    d_run = demo_sub.add_parser("run", help="对内置示例跑一次")
    d_run.add_argument("--clean", action="store_true", help="用正常版（所有埋点换掉）")
    d_run.add_argument("--sandbox", action="store_true", help="开沙箱，执行写接口")
    d_run.add_argument("--out", default=default_out)
    d_run.set_defaults(func=cmd_demo_run)

    d_check = demo_sub.add_parser("selfcheck", help="测试记录 T0：正常版零差异自检")
    d_check.add_argument("--out", default=default_out)
    d_check.add_argument("--no-record", action="store_true", help="只检查，不写测试记录")
    d_check.set_defaults(func=cmd_demo_selfcheck)

    d_verify = demo_sub.add_parser("verify", help="埋点核对：比较器的原始差异要和答案文件逐条对上")
    d_verify.add_argument("--answers", required=True, help="答案文件，如 eval/answers_dev.yaml")
    d_verify.add_argument("--out", default=default_out)
    d_verify.set_defaults(func=cmd_demo_verify)

    d_serve = demo_sub.add_parser("serve", help="在本机端口上启动示例新旧服务，方便手动调试")
    d_serve.add_argument("--clean", action="store_true", help="新服务用正常版")
    d_serve.add_argument("--old-port", type=int, default=5001)
    d_serve.add_argument("--new-port", type=int, default=5002)
    d_serve.set_defaults(func=cmd_demo_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
