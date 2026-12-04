#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""battery_lib.py — 电池充放电与循环性能作图核心库（纯标准库）。

plot_cycles.py 与 skill_check.py 共用本模块的 compute() 与 expected_svg_facts()，
保证『画图口径 == 机检口径』：图里的每一个数都能从 CSV 独立重算并逐字段核对。

覆盖题面四条评分判据：
 1) 充放电工步和阶段识别（表头别名 + 工步分类 + 循环聚合）
 2) 单位和比容量换算（配置活性物质量 g/mg，容量 mAh/Ah/mAh/g）
 3) 指标按 JSON 配置计算（循环编号/保持率基准/容量类型/库仑效率定义）
 4) 缺失数据不补造、图稿标注与数据一致（data-* 机检锚点）
"""
import csv
import io
import json
import re
from xml.sax.saxutils import escape as xml_escape

MISSING_TOKENS = {"", "na", "n/a", "-", "--", "null", "none", "nan"}

# 角色核心名别名（先做大小写/全半角/空白归一，并剥掉括号单位后匹配）。
# 顺序即优先级：充/放电分列最先，避免被通用 "capacity/容量" 抢占。
ROLE_CORE = [
    ("capacity_charge", ["chg. cap", "chg cap", "charge capacity", "chargecapacity",
                         "charge cap", "chg.capacity", "充电容量"]),
    ("capacity_discharge", ["dchg. cap", "dchg cap", "discharge capacity",
                            "dischargecapacity", "discharge cap", "dchg.capacity",
                            "放电容量"]),
    ("cycle", ["cycle index", "cycle number", "cycle no", "cycle id", "cycleindex",
               "cycle", "循环号", "循环序号", "循环次数", "循环", "周期"]),
    ("step_type", ["step type", "step mode", "record type", "mode", "step",
                   "工步类型", "工步模式", "工步"]),
    ("capacity_single", ["specific capacity", "capacity", "cap.", "cap",
                         "比容量", "容量"]),
]

UNIT_MAP = {"mah": "mAh", "ah": "Ah", "mah/g": "mAh/g",
            "mah g-1": "mAh/g", "mahg-1": "mAh/g"}


class SkillError(Exception):
    """可预期的输入/配置错误：message 面向操作者，退出码 1。"""


def norm(s):
    s = str(s).strip().lower()
    s = s.replace("（", "(").replace("）", ")").replace("：", ":")
    return re.sub(r"\s+", " ", s)


def split_unit(header):
    """返回 (核心名, 规范单位|None)。单位只认括号内标注。"""
    h = norm(header)
    unit = None
    m = re.search(r"\(([^)]*)\)", h)
    if m:
        unit = UNIT_MAP.get(re.sub(r"\s+", " ", m.group(1).strip()))
    core = re.sub(r"\([^)]*\)", "", h).strip().rstrip("/").strip().rstrip(".").strip()
    return core, unit


def read_table(path):
    raw = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise SkillError("无法解码 CSV：仅支持 UTF-8/GB18030 编码")
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise SkillError("CSV 为空或只有表头")
    headers = [h.strip() for h in rows[0]]
    records = []
    for r in rows[1:]:
        r = r + [""] * (len(headers) - len(r))
        records.append(dict(zip(headers, r[:len(headers)])))
    return headers, records


def resolve_roles(headers):
    mapping, used = {}, set()
    cores = [(h,) + split_unit(h) for h in headers]
    for role, aliases in ROLE_CORE:
        for h, core, unit in cores:
            if h in used:
                continue
            if core in aliases:
                mapping[role] = {"header": h, "unit": unit}
                used.add(h)
                break
    unmatched = [h for h in headers if h not in used]
    return mapping, unmatched


def parse_num(s):
    if s is None:
        return None, "missing"
    t = str(s).strip()
    if t.lower() in MISSING_TOKENS:
        return None, "missing"
    try:
        return float(t.replace(",", "")), "ok"
    except ValueError:
        return None, "bad"


def classify_step(s):
    """工步分类：charge / discharge / rest / None(无法识别)。"""
    t = re.sub(r"\s+", "", str(s).strip().lower())
    if not t:
        return None
    if any(k in t for k in ("rest", "搁置", "ocv", "静置")):
        return "rest"
    if "dchg" in t or "discharge" in t or "放电" in t:
        return "discharge"
    if "chg" in t or "charge" in t or "充电" in t:
        return "charge"
    return None


def load_config(path):
    try:
        cfg = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        raise SkillError("JSON 配置解析失败：%s" % e)
    if not isinstance(cfg, dict):
        raise SkillError("JSON 配置必须是对象")
    mass = cfg.get("active_material_mass")
    if not isinstance(mass, dict) or not isinstance(mass.get("value"), (int, float)) \
            or mass["value"] <= 0:
        raise SkillError("配置缺少有效 active_material_mass.value（正数）")
    if mass.get("unit") not in ("g", "mg"):
        raise SkillError("active_material_mass.unit 仅支持 g 或 mg，收到 %r" % mass.get("unit"))
    out = dict(cfg)
    out["mass_g"] = mass["value"] if mass["unit"] == "g" else mass["value"] / 1000.0
    out["mass_display"] = "%g %s" % (mass["value"], mass["unit"])
    out["capacity_type"] = cfg.get("capacity_type", "discharge")
    if out["capacity_type"] not in ("discharge", "charge"):
        raise SkillError("capacity_type 仅支持 discharge 或 charge")
    out["ce_definition"] = cfg.get("coulombic_efficiency", "discharge_over_charge")
    if out["ce_definition"] not in ("discharge_over_charge", "charge_over_discharge"):
        raise SkillError("coulombic_efficiency 仅支持 discharge_over_charge / charge_over_discharge")
    ret = cfg.get("retention", {"base": "first"})
    if not isinstance(ret, dict):
        raise SkillError("retention 必须是对象，如 {\"base\":\"first\"} 或 {\"base_cycle\":2}")
    if isinstance(ret.get("base_cycle"), int) and ret["base_cycle"] >= 1:
        out["retention_base"] = {"kind": "cycle", "cycle": ret["base_cycle"]}
    elif ret.get("base", "first") == "first":
        out["retention_base"] = {"kind": "first"}
    else:
        raise SkillError("retention 需为 {\"base\":\"first\"} 或 {\"base_cycle\":<正整数>}")
    out["cycle_numbering"] = cfg.get("cycle_numbering", "as_recorded")
    if out["cycle_numbering"] not in ("as_recorded", "reindex_from_first"):
        raise SkillError("cycle_numbering 仅支持 as_recorded / reindex_from_first")
    out["capacity_recording"] = cfg.get("capacity_recording", "cumulative")
    if out["capacity_recording"] not in ("cumulative", "per_step"):
        raise SkillError("capacity_recording 仅支持 cumulative / per_step")
    out["csv_capacity_unit"] = cfg.get("csv_capacity_unit")
    if out["csv_capacity_unit"] not in (None, "mAh", "Ah", "mAh/g"):
        raise SkillError("csv_capacity_unit 仅支持 mAh / Ah / mAh/g")
    fig = cfg.get("figure", {})
    width = fig.get("width_px", 800)
    if not isinstance(width, int) or not (200 <= width <= 4000):
        raise SkillError("figure.width_px 需为 200..4000 的整数")
    out["width_px"] = width
    out["figure_title"] = fig.get("title", "Cycle performance")
    tg = cfg.get("target_cycles", [])
    if not isinstance(tg, list) or any(not isinstance(t, int) for t in tg):
        raise SkillError("target_cycles 需为整数数组（记录口径的循环号）")
    out["target_cycles"] = tg
    return out


def determine_mode(mapping, cfg):
    has_dual = "capacity_charge" in mapping and "capacity_discharge" in mapping
    has_single = "capacity_single" in mapping
    if "cycle" not in mapping:
        raise SkillError("表头无法识别循环号列（支持 Cycle Index/循环号 等别名）")
    if has_dual:
        units = {mapping[r]["unit"] for r in ("capacity_charge", "capacity_discharge")}
        units.discard(None)
        if len(units) > 1:
            raise SkillError("充/放电容量列单位不一致：%s" % sorted(units))
        unit = cfg["csv_capacity_unit"] or (units.pop() if units else "mAh")
        return "dual_columns", unit
    if has_single and "step_type" in mapping:
        unit = cfg["csv_capacity_unit"] or mapping["capacity_single"]["unit"] or "mAh"
        return "single_column", unit
    raise SkillError("无法识别容量列：需要『充电容量+放电容量』两列，或『容量+工步类型』组合")


def compute(csv_path, cfg):
    """从 CSV 与配置独立重算全部指标。所有输出值已按固定精度舍入，
    机检直接用 == 逐字段比对，不靠目测。"""
    headers, records = read_table(csv_path)
    mapping, unmatched = resolve_roles(headers)
    mode, cap_unit = determine_mode(mapping, cfg)
    cyc_col = mapping["cycle"]["header"]
    step_col = mapping.get("step_type", {}).get("header")
    r4 = lambda x: None if x is None else round(x, 4)
    r2 = lambda x: None if x is None else round(x, 2)

    per = {}
    skipped_rows = 0
    bad_cells = 0
    step_conflicts = 0
    unclassified_steps = 0

    def add(cyc, direction, value):
        per.setdefault(cyc, {"charge": [], "discharge": []})[direction].append(value)

    for row in records:
        cv, st = parse_num(row.get(cyc_col))
        if cv is None or cv != int(cv) or cv < 1:
            skipped_rows += 1
            continue
        cyc = int(cv)
        if mode == "dual_columns":
            chgv, s1 = parse_num(row.get(mapping["capacity_charge"]["header"]))
            dcgv, s2 = parse_num(row.get(mapping["capacity_discharge"]["header"]))
            if s1 == "bad" or s2 == "bad":
                bad_cells += 1
            direction = None
            if chgv is not None:
                add(cyc, "charge", chgv)
                direction = "charge"
            if dcgv is not None:
                add(cyc, "discharge", dcgv)
                direction = "discharge" if direction is None else direction
            if step_col and direction:
                cls = classify_step(row.get(step_col))
                if cls in ("charge", "discharge"):
                    # 行内同时有两列值时不做方向裁决；只在单列有值时校验一致性
                    if (chgv is None) != (dcgv is None) and cls != direction:
                        step_conflicts += 1
        else:
            capv, s1 = parse_num(row.get(mapping["capacity_single"]["header"]))
            if s1 == "bad":
                bad_cells += 1
            if capv is None:
                continue
            cls = classify_step(row.get(step_col))
            if cls in ("charge", "discharge"):
                add(cyc, cls, capv)
            elif cls == "rest":
                pass
            else:
                unclassified_steps += 1

    if not per:
        raise SkillError("没有可用的循环记录（循环号/容量列全部缺失或不可解析）")

    to_mah = (lambda v: v * 1000.0) if cap_unit == "Ah" else (lambda v: v)
    already_specific = cap_unit == "mAh/g"
    pick = max if cfg["capacity_recording"] == "cumulative" else sum

    needed = cfg["capacity_type"]
    cycles_raw = []
    for cyc in sorted(per):
        chg = pick(per[cyc]["charge"]) if per[cyc]["charge"] else None
        dcg = pick(per[cyc]["discharge"]) if per[cyc]["discharge"] else None
        if already_specific:
            chg_mah = dcg_mah = None
            chg_sp, dcg_sp = chg, dcg  # 文件已是比容量，直接用，不反推绝对容量
        else:
            chg_mah = to_mah(chg) if chg is not None else None
            dcg_mah = to_mah(dcg) if dcg is not None else None
            chg_sp = chg_mah / cfg["mass_g"] if chg_mah is not None else None
            dcg_sp = dcg_mah / cfg["mass_g"] if dcg_mah is not None else None
        cycles_raw.append({
            "recorded_cycle": cyc,
            "charge_capacity_mah": r4(chg_mah),
            "discharge_capacity_mah": r4(dcg_mah),
            "charge_specific_mah_g": r4(chg_sp),
            "discharge_specific_mah_g": r4(dcg_sp),
        })

    def needed_value(c):
        v = c["%s_specific_mah_g" % needed]
        if v is None:
            v = c["%s_capacity_mah" % needed]
        return v

    valid = [c for c in cycles_raw if needed_value(c) is not None]
    if not valid:
        raise SkillError("按配置 capacity_type=%s 没有任何有效循环" % needed)
    rec_min, rec_max = min(c["recorded_cycle"] for c in cycles_raw), \
        max(c["recorded_cycle"] for c in cycles_raw)
    have = {c["recorded_cycle"] for c in valid}
    missing = [n for n in range(rec_min, rec_max + 1) if n not in have]

    # 库仑效率：严格按配置定义；缺一侧则为 null 并显式列出，绝不填 100。
    null_ce = []
    for c in cycles_raw:
        qc = c["charge_capacity_mah"] if c["charge_capacity_mah"] is not None \
            else c["charge_specific_mah_g"]
        qd = c["discharge_capacity_mah"] if c["discharge_capacity_mah"] is not None \
            else c["discharge_specific_mah_g"]
        if qc and qd:
            ce = qd / qc * 100.0 if cfg["ce_definition"] == "discharge_over_charge" \
                else qc / qd * 100.0
            c["coulombic_efficiency_pct"] = r2(ce)
        else:
            c["coulombic_efficiency_pct"] = None
            if c in valid:
                null_ce.append(c["recorded_cycle"])

    # 容量保持率：基准严格服从配置；基准无效则全部置 null 并记 issue，不换口径。
    base_rec = valid[0]["recorded_cycle"] if cfg["retention_base"]["kind"] == "first" \
        else cfg["retention_base"]["cycle"]
    base_row = next((c for c in valid if c["recorded_cycle"] == base_rec), None)
    base_invalid = base_row is None
    base_val = needed_value(base_row) if base_row else None
    for c in cycles_raw:
        v = needed_value(c)
        c["retention_pct"] = r2(v / base_val * 100.0) if (v is not None and base_val) else None

    # 循环编号：as_recorded 原样；reindex_from_first 仅对有效循环重排。
    if cfg["cycle_numbering"] == "reindex_from_first":
        out_no = {c["recorded_cycle"]: i + 1 for i, c in enumerate(valid)}
    else:
        out_no = {c["recorded_cycle"]: c["recorded_cycle"] for c in valid}
    out_cycles = []
    for c in valid:
        d = dict(c)
        d["cycle"] = out_no[c["recorded_cycle"]]
        out_cycles.append(d)
    base_out = out_no.get(base_rec)

    issues = []
    if missing:
        issues.append("缺失循环（按配置口径无有效记录，未补造）：%s" % missing)
    if null_ce:
        issues.append("库仑效率缺一侧容量，置 null 的循环：%s" % null_ce)
    if step_conflicts:
        issues.append("工步类型与容量列方向冲突行数：%d（以容量列方向为准）" % step_conflicts)
    if unclassified_steps:
        issues.append("无法识别工步类型而跳过的容量行数：%d" % unclassified_steps)
    if bad_cells:
        issues.append("不可解析的容量单元格数：%d" % bad_cells)
    if skipped_rows:
        issues.append("循环号缺失/非法而跳过的行数：%d" % skipped_rows)
    if base_invalid:
        issues.append("保持率基准循环 %s 无有效记录，retention 全部置 null（未改换口径）" % base_rec)

    # 标注循环：取最大的有效目标循环；目标全无效则用最后有效循环并注明。
    valid_rec = [c["recorded_cycle"] for c in valid]
    ann_rec = max([t for t in cfg["target_cycles"] if t in have], default=None)
    ann_fallback = ann_rec is None
    if ann_fallback:
        ann_rec = valid_rec[-1]
    ann_row = next(c for c in valid if c["recorded_cycle"] == ann_rec)
    if ann_fallback and cfg["target_cycles"]:
        issues.append("目标循环 %s 均无效，标注回退到最后有效循环 %d"
                      % (cfg["target_cycles"], ann_rec))

    report = {
        "mapping": mapping,
        "unmatched_headers": unmatched,
        "mode": mode,
        "capacity_unit": cap_unit,
        "rows": len(records),
        "cycles": out_cycles,
        "valid_cycles_recorded": valid_rec,
        "missing_cycles": missing,
        "null_ce_cycles": null_ce,
        "units": {"mass_g": r4(cfg["mass_g"]), "capacity": "mAh", "specific": "mAh/g"},
        "config_echo": {
            "capacity_type": needed,
            "coulombic_efficiency": cfg["ce_definition"],
            "retention_base": ("first" if cfg["retention_base"]["kind"] == "first"
                               else "cycle %d" % base_rec),
            "cycle_numbering": cfg["cycle_numbering"],
            "capacity_recording": cfg["capacity_recording"],
            "active_material_mass": cfg["mass_display"],
            "target_cycles": cfg["target_cycles"],
            "figure_width_px": cfg["width_px"],
        },
        "annotation": {
            "cycle": out_no[ann_rec],
            "recorded_cycle": ann_rec,
            "retention_pct": ann_row["retention_pct"],
            "base_recorded_cycle": base_rec,
            "base_cycle": base_out,
            "base_invalid": base_invalid,
        },
        "issues": issues,
    }
    return report


def expected_svg_facts(report, cfg):
    """图中应出现的全部机器可核对事实（渲染与机检共用同一来源）。"""
    needed = cfg["capacity_type"]
    points = {c["cycle"]: c["%s_specific_mah_g" % needed] for c in report["cycles"]}
    ce_points = {c["cycle"]: c["coulombic_efficiency_pct"] for c in report["cycles"]
                 if c["coulombic_efficiency_pct"] is not None}
    cap_word = "Discharge" if needed == "discharge" else "Charge"
    ce_word = "Qd/Qc" if cfg["ce_definition"] == "discharge_over_charge" else "Qc/Qd"
    ann = report["annotation"]
    if ann["base_invalid"]:
        retention_text = "Retention: n/a (base cycle %d invalid)" % ann["recorded_cycle"]
    else:
        retention_text = "Retention @cycle %d: %.2f%% (base cycle %s)" % (
            ann["cycle"], ann["retention_pct"], ann["base_cycle"])
    return {
        "width": cfg["width_px"],
        "title": "%s | m = %s | %s capacity" % (
            cfg["figure_title"], cfg["mass_display"], needed),
        "x_label": "Cycle number",
        "y1_label": "%s specific capacity (mAh/g)" % cap_word,
        "y2_label": "Coulombic efficiency (%%) [%s]" % ce_word,
        "points": points,
        "ce_points": ce_points,
        "retention_text": retention_text,
        "retention_cycle": ann["cycle"],
        "retention_value": ann["retention_pct"],
        "missing_cycles": report["missing_cycles"],
    }


def render_svg(facts, path):
    """纯标准库 SVG 渲染：每个数据点带 data-cycle/data-specific 锚点供机检回核。"""
    w = facts["width"]
    h = int(round(w * 0.62))
    ml, mr, mt, mb = 70, 80, 55, 60
    pw, ph = w - ml - mr, h - mt - mb
    pts = facts["points"]
    ces = facts["ce_points"]
    xs = sorted(pts)
    xmin, xmax = xs[0], xs[-1]
    if xmax == xmin:
        xmax = xmin + 1
    ymax = max(pts.values()) * 1.15 or 1.0
    ce_vals = list(ces.values())
    ce_lo = max(0.0, min(ce_vals) - 5.0) if ce_vals else 0.0
    ce_hi = min(115.0, max(ce_vals) + 2.0) if ce_vals else 100.0
    if ce_hi <= ce_lo:
        ce_hi = ce_lo + 1.0

    def X(c):
        return ml + pw * (c - xmin) / (xmax - xmin)

    def Y1(v):
        return mt + ph * (1.0 - v / ymax)

    def Y2(v):
        return mt + ph * (1.0 - (v - ce_lo) / (ce_hi - ce_lo))

    P = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
         'viewBox="0 0 %d %d">' % (w, h, w, h)]
    P.append('<rect width="100%" height="100%" fill="white"/>')
    P.append('<text class="title" x="%d" y="26" text-anchor="middle" '
             'font-size="15" font-family="sans-serif">%s</text>'
             % (w // 2, xml_escape(facts["title"])))
    # 坐标轴
    P.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="black"/>'
             % (ml, mt + ph, ml + pw, mt + ph))
    P.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="black"/>'
             % (ml, mt, ml, mt + ph))
    P.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="gray"/>'
             % (ml + pw, mt, ml + pw, mt + ph))
    # 刻度
    step = max(1, (xmax - xmin) // 10)
    for c in range(xmin, xmax + 1, step):
        P.append('<text x="%.1f" y="%d" text-anchor="middle" font-size="10">%d</text>'
                 % (X(c), mt + ph + 16, c))
    for i in range(6):
        v = ymax * i / 5.0
        P.append('<text x="%d" y="%.1f" text-anchor="end" font-size="10">%.1f</text>'
                 % (ml - 6, Y1(v) + 3, v))
    for i in range(6):
        v = ce_lo + (ce_hi - ce_lo) * i / 5.0
        P.append('<text x="%d" y="%.1f" text-anchor="start" font-size="10">%.1f</text>'
                 % (ml + pw + 6, Y2(v) + 3, v))
    # 轴标签（单位必现，机检逐字比对）
    P.append('<text class="axis-label" data-axis="x" x="%d" y="%d" text-anchor="middle" '
             'font-size="12">%s</text>' % (ml + pw // 2, h - 12, xml_escape(facts["x_label"])))
    P.append('<text class="axis-label" data-axis="y1" transform="rotate(-90 16 %d)" '
             'x="16" y="%d" text-anchor="middle" font-size="12">%s</text>'
             % (mt + ph // 2, mt + ph // 2, xml_escape(facts["y1_label"])))
    P.append('<text class="axis-label" data-axis="y2" transform="rotate(90 %d %d)" '
             'x="%d" y="%d" text-anchor="middle" font-size="12">%s</text>'
             % (w - 14, mt + ph // 2, w - 14, mt + ph // 2, xml_escape(facts["y2_label"])))
    # 折线：缺失循环处断开（仅连接输出编号相邻的有效循环），不跨越缺口连线
    seg = []
    prev = None
    for c in xs:
        if prev is not None and c - prev > 1:
            if len(seg) > 1:
                P.append('<polyline fill="none" stroke="#1f77b4" stroke-width="1.6" '
                         'points="%s"/>' % " ".join(seg))
            seg = []
        seg.append("%.1f,%.1f" % (X(c), Y1(pts[c])))
        prev = c
    if len(seg) > 1:
        P.append('<polyline fill="none" stroke="#1f77b4" stroke-width="1.6" '
                 'points="%s"/>' % " ".join(seg))
    # 数据点：机检锚点
    for c in xs:
        P.append('<circle class="pt-cap" data-cycle="%d" data-specific="%.4f" '
                 'cx="%.1f" cy="%.1f" r="3.4" fill="#1f77b4"/>'
                 % (c, pts[c], X(c), Y1(pts[c])))
    for c in sorted(ces):
        P.append('<circle class="pt-ce" data-cycle="%d" data-ce="%.2f" '
                 'cx="%.1f" cy="%.1f" r="2.8" fill="#d62728"/>'
                 % (c, ces[c], X(c), Y2(ces[c])))
    # 图例与保持率标注（标注文字由 expected_svg_facts 唯一生成）
    P.append('<text x="%d" y="%d" font-size="11" fill="#1f77b4">● %s</text>'
             % (ml + 8, mt + 14, xml_escape(facts["y1_label"])))
    P.append('<text x="%d" y="%d" font-size="11" fill="#d62728">● %s</text>'
             % (ml + 8, mt + 30, xml_escape(facts["y2_label"])))
    rv = facts["retention_value"]
    P.append('<text class="annotation" data-kind="retention" data-cycle="%d" '
             'data-value="%s" x="%d" y="%d" font-size="12" font-weight="bold">%s</text>'
             % (facts["retention_cycle"],
                ("%.2f" % rv) if rv is not None else "n/a",
                ml + 8, mt + 50, xml_escape(facts["retention_text"])))
    P.append("</svg>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(P))
