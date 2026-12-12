"""原型用的示例判断：手写的演示数据，不是模型输出。

- 只覆盖开发集 A1–A8。保留集 B 的答案不进仓库，这里也不能写 B 的判断，否则等于把答案放进了仓库。
- 判断器（第 2 周）接入后，这个文件整个删掉，页面改读真实的模型判断。
- A1 的日期格式故意给成“无法判断”，用来演示：模型没把握时不能直接确认，必须由人给出结论。
"""
from __future__ import annotations

from ..compare import Mapping

SOURCE = "sample"

MAPPINGS: dict[str, list[Mapping]] = {
    "A1": [
        Mapping("$.data.authorName", "$.data.author", "改名", source=SOURCE, confidence=0.93,
                rationale="两边取值都是同一位作者名，类型相同、层级相同；登记表里没有这条改名。"),
    ],
    "A2": [
        Mapping("$.data.list", "$.data.records", "改名", source=SOURCE, confidence=0.9,
                rationale="两边都是图书数组，元素的 id 和书名一一对应。"),
        Mapping("$.data.pageNo", "$.data.current", "改名", source=SOURCE, confidence=0.86,
                rationale="都是当前页码，样例里都等于 1，和请求参数对得上。"),
        Mapping("$.data.pageSize", "$.data.size", "改名", source=SOURCE, confidence=0.86,
                rationale="都是每页条数，样例里都等于 10，和请求参数对得上。"),
    ],
    "A6": [
        Mapping("$.data.branches[*].qty", "$.data.branches[*].available", "改名", source=SOURCE,
                registry_id="R1", confidence=0.97,
                rationale="登记表 R1 写明 qty 改名为 available；三个分馆的取值逐一相等。"),
    ],
}

# 键是 “路径|种类”，种类用映射重比之后的（改名是 renamed）
TRIAGE: dict[str, dict[str, dict]] = {
    "A1": {
        "$.data.authorName|renamed": {
            "verdict": "疑似缺陷", "category": "字段改名", "registry_id": None,
            "rationale": "作者字段改了名，登记表里没有这条；按旧字段名取值的调用方会拿不到作者。"},
        "$.data.publishDate|value": {
            "verdict": "无法判断", "category": "日期格式变化", "registry_id": None,
            "rationale": "日期从纯日期变成带时区的时间。只有一个样例，看不出调用方是否兼容这种格式。"},
    },
    "A2": {
        "$.data.list|renamed": {
            "verdict": "疑似缺陷", "category": "分页格式变化", "registry_id": None,
            "rationale": "列表字段从 list 改成 records，未登记；和页码、每页条数一起，分页结构整体换了一套。"},
        "$.data.pageNo|renamed": {
            "verdict": "疑似缺陷", "category": "分页格式变化", "registry_id": None,
            "rationale": "页码字段改名，未登记，属于同一次分页结构变化。"},
        "$.data.pageSize|renamed": {
            "verdict": "疑似缺陷", "category": "分页格式变化", "registry_id": None,
            "rationale": "每页条数字段改名，未登记，属于同一次分页结构变化。"},
        "$.data.list[*].price|type": {
            "verdict": "疑似缺陷", "category": "类型变化", "registry_id": None,
            "rationale": "价格从字符串变成数字，未登记；按字符串处理价格的调用方会出错。"},
    },
    "A3": {
        "$.data[*]|added": {
            "verdict": "疑似缺陷", "category": "过滤条件未接上", "registry_id": None,
            "rationale": "请求带了 city=盐城，新接口多返回 24 条，样例里有城市为南京的读者，疑似没有按城市过滤。"},
    },
    "A6": {
        "$.data.branches[*].qty|renamed": {
            "verdict": "预期差异", "category": "预期差异已登记", "registry_id": "R1",
            "rationale": "和登记表 R1 一致：库存字段 qty 改名为 available，取值不变。"},
    },
}
