import httpx
import pytest

from recon.checklist import ChecklistError, load_checklist, load_registry
from recon.runner import Runner, fill_path
from recon.demo_harness import CHECKLIST, REGISTRY


def test_demo_checklist_loads():
    items = load_checklist(CHECKLIST)
    assert [i.id for i in items] == [f"A{n}" for n in range(1, 9)] + [f"B{n}" for n in range(1, 8)]
    assert all(i.claimed_status == "已完成" for i in items)
    assert [i.id for i in items if i.writable] == ["A8"]
    assert {e.id for e in load_registry(REGISTRY)} == {"R1", "R2"}


def test_checklist_reports_bad_rows(tmp_path):
    bad = tmp_path / "c.csv"
    bad.write_text("id,old_method,old_path,old_sample,new_method,new_path,new_sample,claimed_status,writable,note\n"
                   "X1,GET,/a,{oops,GET,/b,,已完成,false,\n", encoding="utf-8")
    with pytest.raises(ChecklistError, match="第 2 行"):
        load_checklist(bad)


def test_fill_path_supports_flask_and_fastapi_templates():
    assert fill_path("/api/books/<id>/stock", {"id": 7}) == "/api/books/7/stock"
    assert fill_path("/api/books/<int:id>", {"id": 7}) == "/api/books/7"
    assert fill_path("/v2/books/{id}", {"id": 7}) == "/v2/books/7"
    with pytest.raises(KeyError):
        fill_path("/v2/books/{id}", {})


def test_write_requests_are_blocked_without_sandbox():
    sent = []

    def handler(request):
        sent.append(request.method)
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x")
    item = next(i for i in load_checklist(CHECKLIST) if i.id == "A8")
    run = Runner(client, client).run_item(item)
    assert run.short_circuit == "write_not_executed" and sent == []
    run = Runner(client, client, sandbox=True).run_item(item)  # 开了沙箱但没有重置方法，也不执行
    assert run.short_circuit == "write_not_executed" and sent == []
    resets = []
    run = Runner(client, client, sandbox=True, reset=resets.append).run_item(item)
    assert run.short_circuit is None and sent == ["POST", "POST", "POST"] and resets == ["old", "old", "new"]
