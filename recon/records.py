"""测试记录：test-records/<日期>-<编号>.md 和同名 JSON。"""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))
FINGERPRINT_DIRS = ("recon", "demo", "scripts", "eval")
FINGERPRINT_SUFFIXES = {".py", ".sql", ".csv", ".yaml", ".toml"}


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def source_fingerprint(root: Path | None = None) -> str:
    """还没提交时，用源码指纹标识这次运行用的是哪一版代码。"""
    root = root or project_root()
    files = [root / "pyproject.toml"]
    for d in FINGERPRINT_DIRS:
        base = root / d
        if base.exists():
            files += [p for p in base.rglob("*")
                      if p.is_file() and p.suffix in FINGERPRINT_SUFFIXES
                      and "__pycache__" not in p.parts and "data" not in p.relative_to(root).parts[1:2]]
    digest = hashlib.sha256()
    for p in sorted(files):
        digest.update(str(p.relative_to(root)).encode())
        digest.update(hashlib.sha256(p.read_bytes()).digest())
    return digest.hexdigest()


def git_commit(root: Path | None = None) -> str | None:
    root = root or project_root()
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout.strip()
        return out.stdout.strip() + ("（工作区有未提交改动）" if dirty else "")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def code_version(root: Path | None = None) -> dict:
    commit = git_commit(root)
    return {"commit": commit, "fingerprint": source_fingerprint(root)}


def write_record(code: str, payload: dict, markdown: str, root: Path | None = None) -> tuple[Path, Path]:
    root = root or project_root()
    folder = root / "test-records"
    folder.mkdir(exist_ok=True)
    day = datetime.now(CST).strftime("%Y-%m-%d")
    md_path = folder / f"{day}-{code}.md"
    json_path = folder / f"{day}-{code}.json"
    md_path.write_text(markdown, encoding="utf-8")
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return md_path, json_path
