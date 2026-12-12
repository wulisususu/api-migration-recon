"""本地确认页面（原型）：总览、接口详情（映射确认、差异定性）、证据原文、验收报告预览。

启动：uv run recon serve [--run runs/<run_id>]
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

from ..compare import key_path
from . import review as rv

HERE = Path(__file__).resolve().parent

VERDICT_CLASS = {
    rv.V_CONSISTENT: "ok", rv.V_EXPECTED: "exp", rv.V_DEFECT: "def", rv.V_GAP: "gap",
    rv.V_MISMATCH: "mis", rv.V_PENDING: "pend", rv.T_NOISE: "noise", rv.T_UNSURE: "unk",
}


def _under(path: str, roots: set[str]) -> bool:
    return any(path == r or path.startswith(r + ".") or path.startswith(r + "[") for r in roots)


def render_json(value: Any, block: set[str], keys: set[str], side: str, max_items: int = 5) -> Markup:
    """把响应体排成带缩进的行，差异所在的行加高亮。数组只展示前几项。"""
    out: list[str] = []

    def line(depth: int, html: str, path: str, head: bool) -> None:
        hit = _under(path, block) or (head and path in keys)
        cls = f"ln hl-{side}" if hit else "ln"
        out.append(f'<span class="{cls}">{"  " * depth}{html}</span>')

    def scalar(v: Any) -> str:
        if isinstance(v, dict):
            return "{}"
        if isinstance(v, list):
            return "[]"
        return str(escape(json.dumps(v, ensure_ascii=False)))

    def walk(v: Any, path: str, depth: int, prefix: str, comma: bool) -> None:
        tail = "," if comma else ""
        if isinstance(v, dict) and v:
            line(depth, prefix + "{", path, True)
            entries = list(v.items())
            for i, (k, x) in enumerate(entries):
                name = str(escape(json.dumps(k, ensure_ascii=False)))
                walk(x, key_path(path, k), depth + 1, f"{name}: ", i < len(entries) - 1)
            line(depth, "}" + tail, path, False)
        elif isinstance(v, list) and v:
            line(depth, prefix + "[", path, True)
            shown = v[:max_items]
            for i, x in enumerate(shown):
                walk(x, path + "[*]", depth + 1, "", i < len(v) - 1)
            if len(v) > max_items:
                line(depth + 1, f'<span class="muted">… 还有 {len(v) - max_items} 项没展开</span>', path + "[*]", False)
            line(depth, "]" + tail, path, False)
        else:
            line(depth, prefix + scalar(v) + tail, path, True)

    if value is None:
        return Markup('<span class="ln muted">（没有响应体）</span>')
    walk(value, "$", 0, "", False)
    return Markup("".join(out))


def short(value: Any, limit: int = 80) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "…"


def create_app(run_dir: Path, registry_path: Path | None = None) -> FastAPI:
    run = rv.load_run(Path(run_dir), registry_path)
    app = FastAPI(title="接口迁移验收对账 · 确认页面", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["vclass"] = lambda v: VERDICT_CLASS.get(v, "pend")
    templates.env.filters["short"] = short
    templates.env.globals.update(run=run, CATEGORIES=rv.CATEGORIES, TRIAGE_CHOICES=rv.TRIAGE_CHOICES,
                                 SHORT_NEXT_STEP=rv.SHORT_NEXT_STEP)

    def get_view(item_id: str) -> rv.ItemView:
        raw = run.raw_item(item_id)
        if raw is None:
            raise HTTPException(404, f"没有接口 {item_id}")
        return rv.build_item(run, raw, rv.ReviewState(run.dir))

    def item_context(view: rv.ItemView) -> dict:
        ids = run.item_ids()
        i = ids.index(view.id)
        ob, ok, nb, nk = view.highlights()
        return {
            "v": view,
            "prev_id": ids[i - 1] if i > 0 else None,
            "next_id": ids[i + 1] if i < len(ids) - 1 else None,
            "old_json": render_json(view.body("old#1"), ob, ok, "old"),
            "new_json": render_json(view.body("new"), nb, nk, "new"),
        }

    async def form(request: Request) -> dict[str, str]:
        # 只接受 htmx 发来的请求：跨站表单带不上这个头，避免别的网页偷偷改确认记录
        if request.headers.get("HX-Request") != "true":
            raise HTTPException(400, "只接受页面内的操作")
        body = (await request.body()).decode("utf-8")
        return {k: v[-1].strip() for k, v in parse_qs(body, keep_blank_values=True).items()}

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, v: str | None = None):
        views = rv.build_all(run)
        counts = {name: sum(1 for x in views if x.verdict == name) for name in rv.VERDICT_ORDER}
        shown = [x for x in views if not v or x.verdict == v]
        total = sum(x.decisions_total for x in views)
        done = sum(x.decisions_done for x in views)
        return templates.TemplateResponse(request, "index.html", {
            "views": shown, "all_count": len(views), "counts": counts, "filter": v,
            "decisions_total": total, "decisions_done": done,
        })

    @app.get("/items/{item_id}", response_class=HTMLResponse)
    def item_page(request: Request, item_id: str):
        return templates.TemplateResponse(request, "item.html", item_context(get_view(item_id)))

    def body_response(request: Request, item_id: str, error: str = "") -> HTMLResponse:
        ctx = item_context(get_view(item_id))
        ctx["error"] = error
        return templates.TemplateResponse(request, "_item_body.html", ctx)

    @app.post("/items/{item_id}/mappings/{mid}", response_class=HTMLResponse)
    async def decide_mapping(request: Request, item_id: str, mid: str):
        data = await form(request)
        view = get_view(item_id)
        if mid not in {m.id for m in view.mappings}:
            raise HTTPException(404, "没有这条映射")
        action = data.get("action")
        if action not in ("accept", "reject", "undo"):
            raise HTTPException(400, "未知操作")
        record = None if action == "undo" else {"action": action, "at": rv.now_iso()}
        rv.update_review(run.dir, lambda s: s.set_mapping(item_id, mid, record))
        return body_response(request, item_id)

    @app.post("/items/{item_id}/diffs", response_class=HTMLResponse)
    async def decide_diff(request: Request, item_id: str):
        data = await form(request)
        view = get_view(item_id)
        key = data.get("key", "")
        diff = next((d for d in view.diffs if d.key == key), None)
        if diff is None:
            raise HTTPException(404, "没有这条差异，可能映射刚被改过，请刷新页面")
        action = data.get("action")
        if action == "undo":
            record = None
        elif action == "confirm":
            if not diff.can_confirm:
                return body_response(request, item_id, "这条判断是“无法判断”或没有判断，不能直接确认，请给出结论和理由。")
            record = {"action": "confirm", "at": rv.now_iso()}
        elif action in ("override", "manual"):
            verdict, reason = data.get("verdict", ""), data.get("reason", "")
            if verdict not in rv.TRIAGE_CHOICES:
                return body_response(request, item_id, "请选择结论。")
            if not reason:
                return body_response(request, item_id, "推翻或人工判断时必须写理由。")
            record = {"action": "override" if diff.judgement else "manual", "verdict": verdict,
                      "category": data.get("category", "") or (diff.judgement or {}).get("category", ""),
                      "reason": reason[:300], "at": rv.now_iso()}
        else:
            raise HTTPException(400, "未知操作")
        rv.update_review(run.dir, lambda s: s.set_triage(item_id, key, record))
        return body_response(request, item_id)

    @app.post("/reset")
    async def reset(request: Request):
        await form(request)
        rv.reset_review(run.dir)
        return Response(status_code=200, headers={"HX-Redirect": "/"})

    @app.get("/evidence/{ev_id}", response_class=HTMLResponse)
    def evidence(request: Request, ev_id: str):
        ev = run.evidence.get(ev_id)
        if ev is None:
            raise HTTPException(404, f"没有证据 {ev_id}")
        return templates.TemplateResponse(request, "evidence.html", {"ev": ev})

    @app.get("/report", response_class=HTMLResponse)
    def report(request: Request):
        views = rv.build_all(run)
        return templates.TemplateResponse(request, "report.html", {"views": views, **rv.report_data(run, views)})

    @app.get("/report.md", response_class=PlainTextResponse)
    def report_md():
        text = rv.report_markdown(run, rv.build_all(run))
        return PlainTextResponse(text, headers={
            "Content-Disposition": f'attachment; filename="acceptance-{run.id}.md"'})

    return app
