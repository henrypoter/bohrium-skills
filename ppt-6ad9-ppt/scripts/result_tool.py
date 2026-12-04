#!/usr/bin/env python3
"""result_tool.py — 诚实结果骨架与 edit_plan 校验。仅标准库。
  init-result <case.json> <result.json>   流水线早期落盘诚实骨架, 之后就地增量更新
  check <edit_plan.json> <qa_report.json> 校验证据定位/字段/页结构/op 参数, 0=通过(可有warn)
退出码 0 通过, 1 有 fail, 2 用法错误。"""
import json, re, sys

EV = re.compile(r"(Fig\.?|Figure|Table|表|图|§|Sec\.?|p\.|page|Eq\.?|式)\s*\w+", re.I)


def _load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _dump(o, p):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False, indent=1)


def init_result(case_path, out_path):
    case = _load(case_path)
    oc = case.get("output_contract", {})
    if isinstance(oc, dict):
        fields = list(oc.keys())
    elif isinstance(oc, list):
        fields = [str(x) for x in oc]
    else:
        fields = []
    if not fields:      # case.json 未给 output_contract 时用标准四字段兜底, 不留空 output
        fields = ["editable_deck", "evidence_map", "render_previews", "change_records"]
    res = {
        "case_id": case.get("case_id", "unknown"),
        "status": "partial",
        "output": {f: None for f in fields},
        "sources": [],
        "uncertainties": ["骨架在流水线早期写入, output 字段尚未填充; 若最终仍为空即未产出"],
        "change_log": [],
        "notes": "init-result skeleton; 每阶段就地更新, 禁止留空伪造。",
    }
    _dump(res, out_path)
    print("init-result: %d contract fields -> %s (status=partial)"
          % (len(fields), out_path))
    return 0


def check(plan_path, out_path):
    plan = _load(plan_path)
    fails, warns = [], []
    meta, ops = plan.get("meta", {}), plan.get("ops", [])
    if not ops:
        fails.append("ops 为空: 没有声明任何编辑操作")
    for o in ops:
        kind = o.get("op")
        if kind in ("set_title", "set_body", "set_notes", "replace_text",
                    "set_image", "set_table", "delete_slide", "move_slide") and not o.get("slide"):
            fails.append("op %s: 缺 slide" % o.get("op_id"))
        if kind == "set_image":
            if not o.get("image"):
                fails.append("op %s: set_image 缺 image 路径" % o.get("op_id"))
            if all(o.get(k) is None for k in ("ph_idx", "name", "shape")):
                fails.append("op %s: set_image 需 ph_idx/name/shape 定位图片" % o.get("op_id"))
        if kind == "set_table" and not (o.get("cells") or o.get("find")):
            fails.append("op %s: set_table 需 cells 或 find" % o.get("op_id"))
        if kind == "add_slide" and not o.get("layout"):
            fails.append("op %s: add_slide 缺 layout(母版版式名)" % o.get("op_id"))
        if kind == "replace_text" and not o.get("find"):
            fails.append("op %s: replace_text 缺 find" % o.get("op_id"))
        if kind == "set_body" and not o.get("bullets"):
            warns.append("op %s: set_body bullets 为空" % o.get("op_id"))
        for e in o.get("evidence", []):
            ref = str(e.get("ref", ""))
            if not EV.search(ref) or not e.get("locator"):
                warns.append("op %s: 证据定位不规范 %s" % (o.get("op_id"), e))
        if kind == "set_notes" and len(str(o.get("text", ""))) < 20:
            warns.append("op %s: 备注过短(<20字)" % o.get("op_id"))
    if meta.get("source_deck") is None:
        warns.append("meta.source_deck 未填: 无法溯源编辑基准")
    rep = {"fails": fails, "warns": warns}
    _dump(rep, out_path)
    print("check: %d fails, %d warns -> %s" % (len(fails), len(warns), out_path))
    return 1 if fails else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "init-result":
        sys.exit(init_result(a[1], a[2]))
    if len(a) == 3 and a[0] == "check":
        sys.exit(check(a[1], a[2]))
    sys.exit(__doc__ or 2)
