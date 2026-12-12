from recon.compare import Mapping, apply_mappings, compare, diff_values, group, parse_path, format_path


def kinds(facts):
    return {(f.path, f.kind) for f in facts}


def test_object_and_type_differences():
    old = {"a": 1, "b": "x", "c": "39.80", "d": None}
    new = {"a": 1, "c": 39.8, "d": "2026-12-20", "e": True}
    facts = group(diff_values(old, new))
    assert kinds(facts) == {("$.b", "missing"), ("$.e", "added"), ("$.c", "type"), ("$.d", "value")}


def test_bool_is_not_number():
    assert kinds(group(diff_values({"x": 1}, {"x": True}))) == {("$.x", "type")}


def test_arrays_align_by_id_and_group_by_wildcard():
    old = [{"id": 1, "p": "1.00"}, {"id": 2, "p": "2.00"}]
    new = [{"id": 2, "p": 2.0}, {"id": 1, "p": 1.0}, {"id": 3, "p": 3.0}]
    facts = {f.key(): f for f in group(diff_values(old, new))}
    assert facts[("$[*].p", "type")].count == 2
    assert facts[("$[*]", "added")].count == 1
    assert ("$[*]", "missing") not in facts


def test_arrays_without_id_align_by_index():
    facts = group(diff_values([1, 2, 3], [1, 5]))
    assert kinds(facts) == {("$[*]", "value"), ("$[*]", "missing")}


def test_noise_is_removed():
    old1 = {"traceId": "a", "data": {"x": 1}}
    old2 = {"traceId": "b", "data": {"x": 1}}
    new = {"traceId": "c", "data": {"x": 2}}
    cmp = compare(old1, old2, new)
    assert kinds(cmp.noise) == {("$.traceId", "value")}
    assert kinds(cmp.first_pass) == {("$.data.x", "value")}


def test_container_rename_then_nested_type_difference():
    old = {"data": {"list": [{"id": 1, "price": "39.80"}], "pageNo": 1, "total": 1}}
    new = {"data": {"records": [{"id": 1, "price": 39.8}], "current": 1, "total": 1}}
    maps = [Mapping("$.data.list", "$.data.records", "改名"), Mapping("$.data.pageNo", "$.data.current", "改名")]
    cmp = compare(old, None, new, maps)
    assert kinds(cmp.after_mapping) == {("$.data.list", "renamed"), ("$.data.pageNo", "renamed"),
                                        ("$.data.list[*].price", "type")}
    assert not cmp.rejected_mappings


def test_wildcard_sibling_rename():
    old = {"branches": [{"branchId": 1, "qty": 2}, {"branchId": 2, "qty": 0}]}
    new = {"branches": [{"branchId": 1, "available": 2}, {"branchId": 2, "available": 0}]}
    cmp = compare(old, None, new, [Mapping("$.branches[*].qty", "$.branches[*].available", "改名")])
    assert [(f.kind, f.count) for f in cmp.after_mapping] == [("renamed", 2)]


def test_mapping_must_use_paths_from_first_pass():
    old, new = {"a": 1}, {"b": 1}
    first = compare(old, None, new).first_pass
    result = apply_mappings(new, [Mapping("$.zzz", "$.b", "改名"), Mapping("$.a", "$.nope", "改名")], first)
    assert len(result.rejected) == 2 and not result.renamed


def test_path_round_trip():
    for p in ["$", "$.data.list[*].price", '$.data["a b"]', "$[*][*].x"]:
        assert format_path(parse_path(p)) == p
