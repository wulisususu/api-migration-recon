"""读取 recon.toml。相对路径都按配置文件所在目录解析。"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path


class ConfigError(ValueError):
    pass


@dataclass
class Side:
    base_url: str
    source: Path | None = None
    database: Path | None = None


@dataclass
class Config:
    path: Path
    checklist: Path
    registry: Path | None
    out_dir: Path
    old: Side
    new: Side
    sandbox: bool = False
    reset_command: str = ""
    timeout_s: float = 10.0
    noise_gap_ms: int = 5


def load_config(path: str | Path) -> Config:
    path = Path(path).resolve()
    if not path.exists():
        raise ConfigError(f"找不到配置文件 {path}；可以从 recon.example.toml 复制一份")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.parent

    def rel(value: str | None) -> Path | None:
        return (base / value).resolve() if value else None

    def side(name: str) -> Side:
        section = data.get(name) or {}
        if not section.get("base_url"):
            raise ConfigError(f"[{name}] 缺少 base_url")
        return Side(section["base_url"], rel(section.get("source")), rel(section.get("database")))

    if not data.get("checklist"):
        raise ConfigError("缺少 checklist")
    runner = data.get("runner") or {}
    return Config(
        path=path,
        checklist=rel(data["checklist"]),
        registry=rel(data.get("registry")),
        out_dir=rel(data.get("out_dir") or "runs"),
        old=side("old"),
        new=side("new"),
        sandbox=bool(runner.get("sandbox", False)),
        reset_command=str(runner.get("reset_command", "")),
        timeout_s=float(runner.get("timeout_s", 10)),
        noise_gap_ms=int(runner.get("noise_gap_ms", 5)),
    )
