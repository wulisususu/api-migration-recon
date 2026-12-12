import re
from pathlib import Path

import yaml

from recon.demo_harness import NEW_SERVICE_DIR, selfcheck, verify

ROOT = Path(__file__).resolve().parent.parent
DEV_ANSWERS = ROOT / "eval" / "answers_dev.yaml"


def test_selfcheck_t0_passes(tmp_path):
    passed, rows, _ = selfcheck(tmp_path, record=False)
    assert passed, [r for r in rows if not r["passed"]]


def test_dev_seeds_match_answers(tmp_path):
    passed, rows, _ = verify(DEV_ANSWERS, tmp_path)
    assert passed, [r for r in rows if not r["passed"]]


def test_verify_catches_a_wrong_answer(tmp_path):
    answers = yaml.safe_load(DEV_ANSWERS.read_text(encoding="utf-8"))
    answers["items"]["A1"]["runtime"]["first_pass"].pop()  # 故意删掉一条
    answers["items"]["A7"]["runtime"]["first_pass"].append({"path": "$.data", "kind": "value"})
    broken = tmp_path / "broken.yaml"
    broken.write_text(yaml.safe_dump(answers, allow_unicode=True), encoding="utf-8")
    passed, rows, _ = verify(broken, tmp_path)
    failed = {r["id"] for r in rows if not r["passed"]}
    assert not passed and failed == {"A1", "A7"}


def test_shipped_new_service_has_no_hints():
    """发给模型的代码片段来自这里，不能有开关或提示性的命名。"""
    pattern = re.compile(r"bug|seed|埋点|clean|inject|flag|TODO|FIXME", re.IGNORECASE)
    for path in NEW_SERVICE_DIR.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".sql"}:
            text = path.read_text(encoding="utf-8")
            assert not pattern.search(text), f"{path.name}: {pattern.search(text).group(0)}"
