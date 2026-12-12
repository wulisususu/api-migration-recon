"""确认页面原型：页面能打开，映射确认后会真的重比，确认、推翻、撤销都按汇总规则改结论。"""
import pytest
from fastapi.testclient import TestClient

from recon.demo_harness import REGISTRY, demo_run
from recon.web.app import create_app

HX = {"HX-Request": "true"}


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory):
    store, _ = demo_run(tmp_path_factory.mktemp("runs"), "seeded", sandbox=False)
    return store.dir


@pytest.fixture()
def client(run_dir):
    (run_dir / "review.json").unlink(missing_ok=True)
    return TestClient(create_app(run_dir, REGISTRY))


def post_diff(client, item, **data):
    return client.post(f"/items/{item}/diffs", data=data, headers=HX)


def test_pages_open(client):
    home = client.get("/")
    assert home.status_code == 200
    for item in ("A1", "A5", "B7"):
        assert item in home.text
    assert client.get("/items/A1").status_code == 200
    assert client.get("/items/A4").status_code == 200
    assert client.get("/evidence/ev-1").status_code == 200
    assert client.get("/evidence/ev-99999").status_code == 404
    assert client.get("/report").status_code == 200
    assert client.get("/items/Z9").status_code == 404


def test_writes_need_htmx_header(client):
    resp = client.post("/items/A1/mappings/m1", data={"action": "accept"})
    assert resp.status_code == 400


def test_mapping_triggers_recompare(client):
    before = client.get("/items/A2").text
    assert "$.data.list[*].price" not in before  # 映射之前看不到列表元素里的价格
    for mid in ("m1", "m2", "m3"):
        assert client.post(f"/items/A2/mappings/{mid}", data={"action": "accept"}, headers=HX).status_code == 200
    after = client.get("/items/A2").text
    assert "$.data.list[*].price" in after
    assert "类型不同" in after


def test_confirm_override_and_verdict(client):
    client.post("/items/A1/mappings/m1", data={"action": "accept"}, headers=HX)
    post_diff(client, "A1", key="$.data.authorName|renamed", action="confirm")

    # 无法判断的示例判断不能直接确认
    resp = post_diff(client, "A1", key="$.data.publishDate|value", action="confirm")
    assert "不能直接确认" in resp.text
    # 推翻必须写理由
    resp = post_diff(client, "A1", key="$.data.publishDate|value", action="override", verdict="疑似缺陷", reason="")
    assert "必须写理由" in resp.text
    assert "待确认" in client.get("/items/A1").text

    post_diff(client, "A1", key="$.data.publishDate|value", action="override", verdict="疑似缺陷",
              category="日期格式变化", reason="前端按 YYYY-MM-DD 解析，带时区会显示错")
    page = client.get("/items/A1").text
    assert "疑似缺陷" in page and "2 类问题" in page

    md = client.get("/report.md").text
    assert "### A1" in md and "日期格式变化" in md and "人工推翻" in md

    post_diff(client, "A1", key="$.data.publishDate|value", action="undo")
    assert "还有 1 条差异待确认" in client.get("/items/A1").text


def test_registered_rename_is_expected(client):
    client.post("/items/A6/mappings/m1", data={"action": "accept"}, headers=HX)
    post_diff(client, "A6", key="$.data.branches[*].qty|renamed", action="confirm")
    assert "预期差异" in client.get("/items/A6").text


def test_holdout_has_no_sample_judgements(client):
    """保留集的答案不进仓库，原型也不能给 B 组写示例判断。"""
    from recon.web import samples
    assert not any(k.startswith("B") for k in (*samples.MAPPINGS, *samples.TRIAGE))
    page = client.get("/items/B1").text
    assert 'class="judgement"' not in page and 'class="card mapping' not in page
    assert "人工判断" in page


def test_report_skips_pending(client):
    md = client.get("/report.md").text
    assert "### A7" in md  # 一致的接口不用确认，直接进报告
    assert "### A1" not in md  # 还没确认
    assert "还没确认完的接口" in md
