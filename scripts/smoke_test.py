"""平台连通测试：调用一次开放盐城 OPC 社区平台的模型，顺带测出 JSON 模式和温度参数是否可用。

用法：
    cp .env.example .env   # 填好 OPC_API_KEY（OPC_BASE_URL 已预填）
    uv run python scripts/smoke_test.py

结果写到 runs/smoke/<时间>.json，里面没有密钥，只有脱敏后的请求、响应和 token 用量。
成本按两种单价各算一遍：已确认的单价（输入 1 元、输出 2 元每百万 token），
以及网关模型列表 /models 在调用时刻标的价格（分忙时、闲时）。两者不一致时以平台实际扣费为准。
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CST = timezone(timedelta(hours=8))

DEFAULT_BASE_URL = "https://opencsg.com/aigateway/v1"  # 开放盐城平台的 OpenAI 兼容网关

# 已确认的平台单价（元 / 百万 token），2026-12-11 定下
PRICE_INPUT = 1.0
PRICE_OUTPUT = 2.0


def load_dotenv(path: Path) -> None:
    """最简单的 .env 读取：KEY=VALUE，已有的环境变量优先。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def cost_yuan(prompt_tokens: int, completion_tokens: int) -> float:
    return prompt_tokens * PRICE_INPUT / 1e6 + completion_tokens * PRICE_OUTPUT / 1e6


def normalize_base_url(url: str) -> str:
    """接受 .../v1 或完整的 .../v1/chat/completions，统一成 SDK 要的 .../v1。"""
    url = url.strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    return url


def fetch_listed_pricing(base_url: str, model: str) -> dict | None:
    """读网关 /models 里该模型的标价（这个列表不需要密钥）。读不到就返回 None，不影响测试。"""
    import httpx

    try:
        resp = httpx.get(base_url + "/models", timeout=20)
        resp.raise_for_status()
        for m in resp.json().get("data", []):
            if m.get("id") == model:
                return (m.get("metadata") or {}).get("pricing")
    except Exception as exc:  # 只是辅助信息
        print(f"读取网关标价失败（不影响测试）：{type(exc).__name__}", file=sys.stderr)
    return None


def _in_window(now: datetime, start: str, end: str) -> bool:
    hm = now.strftime("%H:%M")
    return start <= hm < end if start < end else (hm >= start or hm < end)


def listed_rate(pricing: dict, now: datetime) -> dict:
    """按北京时间找当前生效的时段价；没有时段价就用基础价。单位：元 / 百万 token。"""
    def pick(block: dict) -> dict:
        inp = block.get("input_token_price") or {}
        out = block.get("output_token_price") or {}
        return {"input": inp.get("price_per_million"), "cached_input": inp.get("cached_price_per_million"),
                "output": out.get("price_per_million")}

    for rule in pricing.get("time_prices") or []:
        if _in_window(now, rule.get("start", "00:00"), rule.get("end", "24:00")):
            return {"rule": rule.get("rule_name"), **pick(rule)}
    return {"rule": "基础价", **pick(pricing)}


def listed_cost(rate: dict, prompt_tokens: int, cached_tokens: int, completion_tokens: int) -> float | None:
    if rate.get("input") is None or rate.get("output") is None:
        return None
    cached_price = rate.get("cached_input") if rate.get("cached_input") is not None else rate["input"]
    return ((prompt_tokens - cached_tokens) * rate["input"] + cached_tokens * cached_price
            + completion_tokens * rate["output"]) / 1e6


SYSTEM = "你是连通性测试助手。只输出一个 JSON 对象，不要输出其他文字。"
USER = '请原样返回：{"ok": true, "echo": "接口迁移验收对账助手"}'


def main() -> int:
    load_dotenv(ROOT / ".env")
    base_url = normalize_base_url(os.environ.get("OPC_BASE_URL", "") or DEFAULT_BASE_URL)
    api_key = os.environ.get("OPC_API_KEY", "").strip()
    model = os.environ.get("OPC_MODEL", "deepseek-v4.1-flash-1017").strip()
    if not base_url or not api_key:
        print("缺少 OPC_API_KEY：先 cp .env.example .env，再填上平台给的密钥。", file=sys.stderr)
        return 2

    from openai import OpenAI

    # 连不上时只重试 1 次；SDK 默认重试 2 次，加上 60 秒超时，网络不通要等好几分钟才报错
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=60, max_retries=1)
    pricing = fetch_listed_pricing(base_url, model)
    attempts: list[dict] = []

    def try_call(label: str, **extra) -> tuple[bool, object]:
        started = time.monotonic()
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": USER}],
                max_tokens=4096,
                **extra,
            )
        except Exception as exc:  # 平台不支持某个参数时通常是 400
            attempts.append({"label": label, "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                             "latency_ms": round((time.monotonic() - started) * 1000)})
            return False, exc
        latency = round((time.monotonic() - started) * 1000)
        choice = resp.choices[0]
        content = choice.message.content or ""
        usage = resp.usage
        details = getattr(usage, "completion_tokens_details", None)
        reasoning_tokens = getattr(details, "reasoning_tokens", None) if details else None
        has_reasoning_text = bool(getattr(choice.message, "reasoning_content", None))
        prompt_details = getattr(usage, "prompt_tokens_details", None) if usage else None
        cached_tokens = (getattr(prompt_details, "cached_tokens", None) or 0) if prompt_details else 0
        rate = listed_rate(pricing, datetime.now(CST)) if pricing else None
        try:
            parsed = json.loads(content)
            json_ok = isinstance(parsed, dict) and parsed.get("ok") is True
        except json.JSONDecodeError:
            json_ok = False
        attempts.append({
            "label": label,
            "ok": True,
            "model": resp.model,
            "finish_reason": choice.finish_reason,
            "latency_ms": latency,
            "prompt_tokens": usage.prompt_tokens if usage else None,
            "completion_tokens": usage.completion_tokens if usage else None,
            "reasoning_tokens": reasoning_tokens,
            "cached_prompt_tokens": cached_tokens,
            "has_reasoning_text": has_reasoning_text,
            "content_empty": not content.strip(),
            "content_is_valid_json": json_ok,
            "content": content[:500],
            "cost_yuan": round(cost_yuan(usage.prompt_tokens, usage.completion_tokens), 6) if usage else None,
            "listed_rate": rate,
            "cost_yuan_listed": (round(c, 6) if (c := listed_cost(rate, usage.prompt_tokens, cached_tokens,
                                                                   usage.completion_tokens)) is not None else None)
                                if (usage and rate) else None,
        })
        return True, resp

    from openai import APIConnectionError, AuthenticationError, PermissionDeniedError

    json_mode_ok, result = try_call("json_mode+temperature0", response_format={"type": "json_object"}, temperature=0)
    if isinstance(result, (AuthenticationError, PermissionDeniedError)):
        # 密钥问题和 JSON 模式无关，不再换参数重试，免得把“密钥错”误记成“不支持 JSON 模式”
        print("鉴权失败：检查 .env 里的 OPC_API_KEY 是否完整、是否已在平台开通。", file=sys.stderr)
    elif isinstance(result, APIConnectionError):
        # 网络问题同样和 JSON 模式无关，不再重试
        has_proxy = any(os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"))
        print("连不上网关" + ("（已设置代理，检查代理是否在运行）。" if has_proxy else
              "，且当前终端没有设置 HTTPS_PROXY：这台机器出网要走代理，请在设置了代理的普通用户终端里运行。"),
              file=sys.stderr)
    elif not json_mode_ok:
        try_call("json_mode_only", response_format={"type": "json_object"})
        try_call("plain")

    out_dir = ROOT / "runs" / "smoke"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(CST).strftime("%Y%m%d-%H%M%S")
    record = {
        "captured_at": datetime.now(CST).isoformat(timespec="seconds"),
        "base_url_host": base_url.split("//", 1)[-1].split("/", 1)[0],
        "model_requested": model,
        "request_redacted": {"system": SYSTEM, "user": USER, "max_tokens": 4096},
        "attempts": attempts,
        "price_yuan_per_million": {"input": PRICE_INPUT, "output": PRICE_OUTPUT},
        "listed_pricing_at_call": pricing,
    }
    out = out_dir / f"{stamp}.json"
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    for a in attempts:
        if a["ok"]:
            print(f"[{a['label']}] 成功  {a['latency_ms']} ms  输入 {a['prompt_tokens']} / 输出 {a['completion_tokens']} token"
                  f"（推理 {a['reasoning_tokens']}）  JSON 合法：{a['content_is_valid_json']}  正文为空：{a['content_empty']}")
            rate = a.get("listed_rate") or {}
            print(f"    成本：按 1/2 元单价 {a['cost_yuan']} 元；按网关标价（{rate.get('rule', '未读到')}）"
                  f" {a.get('cost_yuan_listed')} 元")
        else:
            print(f"[{a['label']}] 失败  {a['error']}")
    print(f"记录已写到 {out.relative_to(ROOT)}")
    return 0 if any(a["ok"] for a in attempts) else 1


if __name__ == "__main__":
    sys.exit(main())
