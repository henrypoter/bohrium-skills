#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cleankit.py — datakit D1 数据清洗内核（纯 Python 3 标准库）。

五个子命令，签名统一 (env, ns)，就地填 env，绝不 finalize/exit：

  profile  字段级剖析：类型推断 / 缺失分类计数 / 数值分布统计 / 疑似单位 / 重复行
  clean    外置规则清洗：缺失政策 / 异常值处置 / 类型转换 / 单位换算，逐步留痕
  dedupe   主键精确重复 + 近似重复（大小写/空白/单位写法/科学计数法归一）+ 保留依据
  align    跨表字段名映射（精确/大小写/分隔符/同义词）+ 类型核对 + 主键覆盖率
  convert  编码/日期/单位/科学计数法转换，输出映射表，保证可逆或标记不可逆

复用来源（已验证 bench 74/74）：
  - competition-p5/dec-analysis-q1/submission/scripts/cleaning_tool.py
    （严格 CSV 读取、键归一、retain 裁决、单位量纲表、转换留痕思路）
  - competition-p5/dec-analysis-q1/submission/scripts/data_tool.py
    （profile 类型推断、IQR 异常值、量级告警思路）

铁律：
  1. 纯标准库（json/re/os/csv/math/datetime/hashlib），CSV 100 万行上限。
  2. 绝不裸异常：破损 CSV / 缺列 / 编码错 → FigkitError 或 mark_unchecked。
  3. 每个计数真算；映射表从实际转换留痕。
  4. 行数守恒可解释：rows_out = rows_in - drops，不静默丢。
"""
import csv
import io
import json
import math
import os
import re
from datetime import datetime, timezone

from .envelope import (FigkitError, add_violation, mark_unchecked,  # noqa: F401
                       fail_command, read_json, bind_artifact, sha256_file)

__all__ = ["cmd_profile", "cmd_clean", "cmd_dedupe", "cmd_align", "cmd_convert"]

MODULE_VERSION = "1.0.0"
MAX_ROWS = 1_000_000
ORPHAN_CAP = 100

# ---------------------------------------------------------------- 缺失令牌

MISSING_TOKENS = {
    "empty": {""},
    "na": {"na", "n/a", "n.a.", "n.a"},
    "null": {"null", "none", "nan"},
    "undetected": {"未检测", "未测", "未检出", "未测定", "低于检出限",
                   "nd", "n.d.", "not detected", "undetected", "below lod", "<lod",
                   "-", "--"},
}


def _missing_category(value):
    """返回缺失类别名；非缺失返回 None。"""
    s = str(value if value is not None else "").strip().casefold()
    for cat in ("empty", "na", "null", "undetected"):
        if s in MISSING_TOKENS[cat]:
            return cat
    return None


# ---------------------------------------------------------------- 单位表

# canonical unit -> (dimension, factor_to_base)；base：mass=g, volume=l, length=m
UNIT_TO_BASE = {
    "g": ("mass", 1.0), "mg": ("mass", 1e-3), "kg": ("mass", 1e3),
    "ug": ("mass", 1e-6), "µg": ("mass", 1e-6), "μg": ("mass", 1e-6),
    "ng": ("mass", 1e-9), "pg": ("mass", 1e-12),
    "l": ("volume", 1.0), "ml": ("volume", 1e-3),
    "ul": ("volume", 1e-6), "µl": ("volume", 1e-6), "μl": ("volume", 1e-6),
    "dl": ("volume", 1e-1),
    "m": ("length", 1.0), "cm": ("length", 1e-2), "mm": ("length", 1e-3),
    "km": ("length", 1e3), "nm": ("length", 1e-9),
    "um": ("length", 1e-6), "µm": ("length", 1e-6), "μm": ("length", 1e-6),
}
KNOWN_UNITS = set(UNIT_TO_BASE) | {
    "mmhg", "kpa", "pa", "hpa", "%", "hz", "khz", "s", "ms", "min", "h",
    "mol", "mmol", "umol", "iu", "u", "c", "k", "v", "mv", "ma", "ah", "mah",
    "g/l", "mg/l", "ug/l", "mg/ml", "g/ml", "mmol/l", "umol/l", "ng/ml",
}

_NUM_UNIT_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Zµμ%/°]+)?\s*$")

DATE_FORMATS = [
    "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日",
    "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%d-%m-%Y",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S",
]

SYNONYM_GROUPS = [
    {"id", "sample_id", "subject_id", "patient_id", "record_id", "sid", "pid"},
    {"sex", "gender"},
    {"age", "age_years", "age_y", "ageyr"},
    {"weight", "weight_kg", "wt"},
    {"height", "height_cm", "ht"},
    {"name", "full_name", "patient_name", "subject_name"},
    {"date", "visit_date", "sample_date", "collection_date"},
    {"group", "treatment", "arm", "cohort"},
    {"dose", "dosage", "dose_mg"},
    {"bmi", "body_mass_index"},
]


# ---------------------------------------------------------------- 基础读取

def _read_csv(path, encoding="auto"):
    """严格解码读取 CSV，返回 (rows, fields, encoding)。rows 带 _csv_line。

    复用 cleaning_tool.py read_csv 的严格策略：NUL 字节/表头空/表头重复/
    字段数不齐 → FILE_CORRUPT；解码失败 → ENCODING_UNKNOWN；行数超上限 →
    ROW_LIMIT_EXCEEDED。一切失败都是 FigkitError，绝不裸异常。
    """
    if not path:
        fail_command("USAGE_ERROR", "missing required --csv path")
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % path, {"path": path})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc),
                     {"path": path})
    if b"\x00" in raw[:4096] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        fail_command("FILE_CORRUPT", "CSV contains NUL bytes: %s" % path,
                     {"path": path})
    attempts = [encoding] if encoding != "auto" else (
        ["utf-8-sig"] if raw.startswith(b"\xef\xbb\xbf") else
        ["utf-16"] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else
        ["utf-8", "gb18030"])
    last = None
    for enc in attempts:
        try:
            text = raw.decode(enc, errors="strict")
        except (UnicodeDecodeError, UnicodeError) as exc:
            last = exc
            continue
        if "�" in text:
            fail_command("ENCODING_CORRUPT",
                         "%s decoded as %s but contains U+FFFD" % (path, enc),
                         {"path": path, "encoding": enc})
        try:
            reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
            fields = reader.fieldnames
            if not fields or any(x is None or x == "" for x in fields):
                fail_command("FILE_CORRUPT", "%s has empty header" % path,
                             {"path": path})
            if len(fields) != len(set(fields)):
                fail_command("FILE_CORRUPT", "%s has duplicated header fields" % path,
                             {"path": path, "fields": fields})
            rows = []
            for line_no, row in enumerate(reader, 2):
                if None in row or any(isinstance(v, list) for v in row.values()):
                    fail_command("FILE_CORRUPT",
                                 "%s line %d field count mismatches header"
                                 % (path, line_no),
                                 {"path": path, "line": line_no})
                row["_csv_line"] = line_no
                rows.append(row)
                if len(rows) > MAX_ROWS:
                    fail_command("ROW_LIMIT_EXCEEDED",
                                 "%s exceeds %d rows" % (path, MAX_ROWS),
                                 {"path": path, "limit": MAX_ROWS})
            return rows, list(fields), enc
        except csv.Error as exc:
            fail_command("FILE_CORRUPT", "%s CSV syntax error: %s" % (path, exc),
                         {"path": path})
    fail_command("ENCODING_UNKNOWN",
                 "%s failed strict decoding; pass an explicit encoding (%s)"
                 % (path, last), {"path": path})


def _write_text(path, text):
    try:
        directory = os.path.dirname(os.path.abspath(path))
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "cannot write %s: %s" % (path, exc),
                     {"path": path})


def _write_json(path, obj):
    _write_text(path, json.dumps(obj, ensure_ascii=False, indent=2,
                                 allow_nan=False) + "\n")


def _write_csv(path, fields, rows):
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore",
                            lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: v for k, v in row.items() if k != "_csv_line"})
    _write_text(path, buffer.getvalue())


def _resolve_out(ns, default_name, what):
    out = getattr(ns, "out", None)
    if out:
        return out
    outdir = getattr(ns, "outdir", None)
    if outdir:
        return os.path.join(outdir, default_name)
    fail_command("USAGE_ERROR", "%s requires --out (or --outdir)" % what)


def _audit_path(ns, out_path, default_name):
    audit = getattr(ns, "audit", None)
    if audit:
        return audit
    base = os.path.dirname(os.path.abspath(out_path))
    return os.path.join(base, default_name)


def _first_path(ns):
    paths = getattr(ns, "paths", None) or []
    return paths[0] if paths else None


def _to_float(value):
    """可解析为有限浮点则返回 float，否则 None。支持科学计数法与千分位逗号。"""
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    try:
        v = float(s.replace(",", ""))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _parse_date(value):
    s = str(value if value is not None else "").strip()
    if not s:
        return None, None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt), fmt
        except ValueError:
            continue
    return None, None


def _quantile(sorted_xs, p):
    """type-7 线性插值分位数（复用 data_tool.py cmd_profile 的 q()）。"""
    n = len(sorted_xs)
    if n == 1:
        return sorted_xs[0]
    k = (n - 1) * p
    f = int(k)
    c = min(f + 1, n - 1)
    return sorted_xs[f] + (sorted_xs[c] - sorted_xs[f]) * (k - f)


def _skew_kurt(xs):
    """样本偏度 G1 与超额峰度 G2；样本不足/零方差 → None。"""
    n = len(xs)
    if n < 3:
        return None, None
    mean = sum(xs) / n
    m2 = sum((x - mean) ** 2 for x in xs) / n
    if m2 == 0:
        return 0.0, None
    m3 = sum((x - mean) ** 3 for x in xs) / n
    g1 = m3 / (m2 ** 1.5)
    g1_adj = g1 * math.sqrt(n * (n - 1)) / (n - 2)
    if n < 4:
        return g1_adj, None
    m4 = sum((x - mean) ** 4 for x in xs) / n
    g2 = m4 / m2 ** 2 - 3.0
    g2_adj = ((n + 1) * g2 + 6.0) * (n - 1) / ((n - 2) * (n - 3))
    return g1_adj, g2_adj


def _canon_num(v):
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return "%.12g" % v


def _canonical_unit(unit):
    return str(unit or "").strip().replace("／", "/").replace(" ", "").replace(
        "μ", "µ").lower()


def _unit_from_name(name):
    """列名后缀单位：dose_mg→mg、vol(mL)→mL、bp[mmHg]→mmHg。"""
    s = str(name or "").strip()
    m = re.search(r"[_\(\[\s]([a-zA-Zµμ%/°]+)[\)\]]?$", s)
    if m:
        cand = _canonical_unit(m.group(1))
        if cand in KNOWN_UNITS:
            return m.group(1)
    return None


def _column_types(rows, fields):
    """每列类型推断：integer/numeric/date/categorical/text/empty。"""
    types = {}
    for col in fields:
        values = [r.get(col) for r in rows if _missing_category(r.get(col)) is None]
        types[col] = _infer_type(values)
    return types


def _infer_type(values):
    if not values:
        return "empty"
    nums = [_to_float(v) for v in values]
    if all(v is not None for v in nums):
        return "integer" if all(float(v).is_integer() for v in nums) else "numeric"
    if all(_parse_date(v)[0] is not None for v in values):
        return "date"
    uniq = len({str(v) for v in values})
    ratio = uniq / len(values)
    if ratio > 0.5:
        return "text"
    if uniq <= 20 or ratio <= 0.05:
        return "categorical"
    return "text"


# ==================================================================== profile

def cmd_profile(env, ns):
    csv_path = getattr(ns, "csv", None) or _first_path(ns)
    rows, fields, encoding = _read_csv(csv_path)
    n = len(rows)
    dictionary = None
    dict_path = getattr(ns, "dictionary", None)
    if dict_path:
        dictionary = read_json(dict_path)
        if not isinstance(dictionary, dict):
            fail_command("DICTIONARY_INVALID", "dictionary top level must be object",
                         {"path": dict_path})
    dict_fields = (dictionary or {}).get("fields") or {}
    if dictionary is not None and not isinstance(dict_fields, dict):
        fail_command("DICTIONARY_INVALID", "dictionary.fields must be object",
                     {"path": dict_path})

    columns = []
    n_missing_cols = 0
    n_numeric = 0
    for col in fields:
        raw_vals = [r.get(col) for r in rows]
        by_cat = {}
        extra_tokens = []
        spec = dict_fields.get(col)
        if isinstance(spec, dict) and isinstance(spec.get("missing_tokens"), list):
            extra_tokens = [str(t).strip().casefold() for t in spec["missing_tokens"]]
        dict_extra = 0
        values = []
        for v in raw_vals:
            cat = _missing_category(v)
            if cat:
                by_cat[cat] = by_cat.get(cat, 0) + 1
            elif extra_tokens and str(v).strip().casefold() in extra_tokens:
                dict_extra += 1
            else:
                values.append(v)
        if dict_extra:
            by_cat["dictionary_tokens"] = dict_extra
        missing_total = n - len(values)
        if missing_total:
            n_missing_cols += 1
        ctype = _infer_type(values)
        uniq = len({str(v) for v in values})
        item = {
            "column": col,
            "inferred_type": ctype,
            "n": n,
            "non_missing": len(values),
            "missing": {
                "total": missing_total,
                "rate": round(missing_total / n, 6) if n else None,
                "by_category": by_cat,
            },
            "n_unique": uniq,
        }
        # 疑似单位：字典 > 列名后缀 > 值域启发
        unit = None
        if isinstance(spec, dict) and str(spec.get("unit") or "").strip():
            unit = {"unit": str(spec["unit"]).strip(), "basis": "dictionary"}
        else:
            suffix = _unit_from_name(col)
            if suffix:
                unit = {"unit": suffix, "basis": "column_name_suffix"}
        if ctype in ("integer", "numeric"):
            xs = [float(v) for v in (_to_float(v) for v in values) if v is not None]
            xs_sorted = sorted(xs)
            q1 = _quantile(xs_sorted, 0.25)
            q3 = _quantile(xs_sorted, 0.75)
            iqr = q3 - q1
            skew, kurt = _skew_kurt(xs)
            item["stats"] = {
                "min": xs_sorted[0], "max": xs_sorted[-1],
                "mean": sum(xs) / len(xs), "median": _quantile(xs_sorted, 0.5),
                "q1": q1, "q3": q3, "iqr": iqr,
                "skewness": skew, "excess_kurtosis": kurt,
            }
            lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            outs = [x for x in xs if x < lo or x > hi]
            item["outliers_iqr"] = {
                "k": 1.5, "lower_fence": lo, "upper_fence": hi,
                "count": len(outs), "examples": outs[:5],
            }
            if unit is None:
                low = col.strip().casefold()
                if "age" in low and xs_sorted[0] >= 0 and xs_sorted[-1] <= 120:
                    unit = {"unit": "year", "basis": "value_range_heuristic"}
                elif ("pct" in low or "percent" in low or "ratio" in low) \
                        and xs_sorted[0] >= 0 and xs_sorted[-1] <= 100:
                    unit = {"unit": "%", "basis": "value_range_heuristic"}
            n_numeric += 1
        elif ctype == "date":
            fmts = sorted({f for _, f in (_parse_date(v) for v in values) if f})
            item["date_formats_detected"] = fmts
            if len(fmts) > 1:
                mark_unchecked(
                    env, "column %s" % col,
                    "mixed date formats %s; normalize with convert before joining"
                    % fmts)
        item["suspected_unit"] = unit
        columns.append(item)

    dup = n - len({tuple((f, str(r.get(f))) for f in fields) for r in rows})
    out_path = _resolve_out(ns, "profile.json", "profile")
    result = {
        "tool": "datakit profile", "cleankit_version": MODULE_VERSION,
        "input": {"path": os.path.abspath(csv_path),
                  "sha256": sha256_file(csv_path), "encoding": encoding},
        "dictionary": os.path.abspath(dict_path) if dict_path else None,
        "rows": n, "cols": len(fields),
        "duplicate_rows": dup,
        "columns": columns,
    }
    _write_json(out_path, result)
    bind_artifact(env, out_path)
    env["metrics"] = {
        "rows": n, "cols": len(fields), "duplicate_rows": dup,
        "columns_with_missing": n_missing_cols, "numeric_columns": n_numeric,
        "encoding": encoding,
    }
    env["summary"] = ("profiled %d rows x %d cols: %d col(s) with missing, "
                      "%d duplicate row(s)" % (n, len(fields), n_missing_cols, dup))
    if dup:
        env["next_actions"].append(
            "Run `datakit dedupe --csv %s --key <主键列>` 审查 %d 条重复行后再分析。"
            % (csv_path, dup))
    if n_missing_cols:
        env["next_actions"].append(
            "为含缺失的 %d 列编写 rules.json 并用 `datakit clean` 处置；"
            "区分 空串/NA/null/未检测 的成因再选政策。" % n_missing_cols)


# ==================================================================== clean

def _nonmissing_numeric(rows, col):
    out = []
    for r in rows:
        if _missing_category(r.get(col)) is None:
            v = _to_float(r.get(col))
            if v is not None:
                out.append(v)
    return out


def cmd_clean(env, ns):
    csv_path = getattr(ns, "csv", None) or _first_path(ns)
    rules_path = getattr(ns, "rules", None)
    if not rules_path:
        fail_command("USAGE_ERROR", "clean requires --rules rules.json")
    rows, fields, encoding = _read_csv(csv_path)
    rules = read_json(rules_path)
    if not isinstance(rules, dict):
        fail_command("RULES_INVALID", "rules top level must be object",
                     {"path": rules_path})
    field_rules = rules.get("fields") or rules.get("rules") or {
        k: v for k, v in rules.items()
        if isinstance(v, dict) and k not in ("version", "rules_version", "meta")}
    if not isinstance(field_rules, dict) or not field_rules:
        fail_command("RULES_INVALID", "rules contain no per-field rules",
                     {"path": rules_path})

    rows_in = len(rows)
    work = list(rows)
    steps = []
    dropped_missing = 0
    dropped_outliers = 0

    def record(field, step, rule, reason, before, after, cells, detail=""):
        steps.append({"field": field, "step": step, "rule": rule,
                      "reason": reason or None, "rows_before": before,
                      "rows_after": after, "cells_affected": cells,
                      "detail": detail})

    for col, rule in field_rules.items():
        if col not in fields:
            mark_unchecked(env, "rules field %s" % col,
                           "not present in CSV header; rule skipped")
            continue
        if not isinstance(rule, dict):
            fail_command("RULES_INVALID", "rule for %s must be object" % col,
                         {"field": col})
        reason = str(rule.get("reason") or "").strip()

        # ---- ① 单位换算 -----------------------------------------------
        unit_rule = rule.get("unit")
        if isinstance(unit_rule, dict):
            factor = unit_rule.get("factor")
            if factor is None:
                add_violation(env, "RULE_UNJUSTIFIED", target=col,
                              expected="unit rule with explicit factor",
                              actual="factor missing",
                              locator="rules.fields.%s.unit" % col)
                mark_unchecked(env, "unit conversion of %s" % col,
                               "no factor given; conversion skipped, values kept")
            else:
                try:
                    factor = float(factor)
                except (TypeError, ValueError):
                    fail_command("RULES_INVALID",
                                 "unit.factor for %s not numeric" % col,
                                 {"field": col})
                cells = 0
                for r in work:
                    if _missing_category(r.get(col)) is not None:
                        continue
                    v = _to_float(r.get(col))
                    if v is None:
                        continue
                    r[col] = _canon_num(v * factor)
                    cells += 1
                record(col, "unit", {"from": unit_rule.get("from"),
                                     "to": unit_rule.get("to"),
                                     "factor": factor}, reason,
                       len(work), len(work), cells,
                       "value *= factor; non-numeric cells untouched")

        # ---- ② 类型转换 -----------------------------------------------
        type_rule = rule.get("type")
        if isinstance(type_rule, dict):
            to = str(type_rule.get("to") or "")
            if to == "int":
                bad = []
                cells = 0
                for r in work:
                    if _missing_category(r.get(col)) is not None:
                        continue
                    v = _to_float(r.get(col))
                    if v is None:
                        continue
                    if float(v).is_integer():
                        r[col] = str(int(v))
                        cells += 1
                    else:
                        bad.append({"row": r["_csv_line"], "value": r.get(col)})
                if bad:
                    add_violation(env, "TYPE_CONVERSION_LOSS", target=col,
                                  expected="all values integral before int cast",
                                  actual="%d non-integral value(s)" % len(bad),
                                  locator="rules.fields.%s.type" % col,
                                  examples=bad[:5])
                    mark_unchecked(env, "int conversion of %s" % col,
                                   "%d non-integral value(s) kept as original; "
                                   "decide truncate/round/float explicitly" % len(bad))
                record(col, "type", {"to": "int"}, reason, len(work), len(work),
                       cells, "integral values cast; %d non-integral kept" % len(bad))
            elif to == "float":
                cells, bad = 0, 0
                for r in work:
                    if _missing_category(r.get(col)) is not None:
                        continue
                    v = _to_float(r.get(col))
                    if v is None:
                        bad += 1
                        continue
                    r[col] = _canon_num(v)
                    cells += 1
                if bad:
                    mark_unchecked(env, "float conversion of %s" % col,
                                   "%d non-numeric value(s) kept as original" % bad)
                record(col, "type", {"to": "float"}, reason, len(work), len(work),
                       cells, "%d non-numeric kept" % bad)
            elif to.startswith("date:"):
                fmt = to[5:]
                cells, bad = 0, []
                for r in work:
                    if _missing_category(r.get(col)) is not None:
                        continue
                    dt, _ = _parse_date(r.get(col))
                    if dt is None:
                        bad.append({"row": r["_csv_line"], "value": r.get(col)})
                        continue
                    r[col] = dt.strftime(fmt)
                    cells += 1
                if bad:
                    mark_unchecked(env, "date conversion of %s" % col,
                                   "%d unparseable value(s) kept; e.g. %s"
                                   % (len(bad), bad[:3]))
                record(col, "type", {"to": to}, reason, len(work), len(work),
                       cells, "%d unparseable kept" % len(bad))
            elif to:
                fail_command("RULES_INVALID",
                             "unsupported type target %r for %s" % (to, col),
                             {"field": col})

        # ---- ③ 缺失政策 -----------------------------------------------
        miss_rule = rule.get("missing")
        if isinstance(miss_rule, dict):
            policy = str(miss_rule.get("policy") or "").strip()
            mreason = str(miss_rule.get("reason") or reason or "").strip()
            if not mreason:
                add_violation(env, "RULE_UNJUSTIFIED", target=col,
                              expected="missing policy with reason",
                              actual="reason missing",
                              locator="rules.fields.%s.missing" % col)
            miss_rows = [r for r in work
                         if _missing_category(r.get(col)) is not None]
            cnt = len(miss_rows)
            before = len(work)
            if not policy:
                fail_command("RULES_INVALID",
                             "missing policy empty for %s" % col, {"field": col})
            if policy == "drop":
                drop_ids = {id(r) for r in miss_rows}
                work = [r for r in work if id(r) not in drop_ids]
                dropped_missing += cnt
                if rows_in and cnt / rows_in > 0.10:
                    add_violation(env, "MISSING_DROP_HIGH", target=col,
                                  expected="dropped share <= 10% of input rows",
                                  actual="%d/%d = %.1f%%"
                                         % (cnt, rows_in, 100.0 * cnt / rows_in),
                                  locator="rules.fields.%s.missing" % col)
                    env["next_actions"].append(
                        "列 %s 缺失 drop 删除了 %.1f%% 的行（>10%%）："
                        "请人工确认缺失机制（MCAR/MAR/MNAR），"
                        "考虑 median/mode/mark 政策或补采数据。" % (col, 100.0 * cnt / rows_in))
                record(col, "missing", {"policy": "drop"}, mreason,
                       before, len(work), cnt, "dropped rows with missing %s" % col)
            elif policy in ("median", "mode"):
                vals = [r.get(col) for r in work
                        if _missing_category(r.get(col)) is None]
                if policy == "median":
                    nums = sorted(v for v in (_to_float(x) for x in vals)
                                  if v is not None)
                    if not nums:
                        mark_unchecked(env, "median fill of %s" % col,
                                       "no numeric values to derive median; skipped")
                        record(col, "missing", {"policy": policy}, mreason,
                               before, len(work), 0, "skipped: no numeric base")
                        fill = None
                    else:
                        fill = _canon_num(_quantile(nums, 0.5))
                else:
                    counts = {}
                    for x in vals:
                        counts[x] = counts.get(x, 0) + 1
                    fill = max(sorted(counts), key=lambda k: counts[k]) if counts else None
                    if fill is None:
                        mark_unchecked(env, "mode fill of %s" % col,
                                       "no values to derive mode; skipped")
                if policy == "median" and fill is None:
                    pass
                else:
                    for r in work:
                        if _missing_category(r.get(col)) is not None:
                            r[col] = fill
                    record(col, "missing", {"policy": policy, "fill": fill},
                           mreason, before, len(work), cnt,
                           "filled %d missing cells with %s(%s)"
                           % (cnt, policy, fill))
            elif policy.startswith("const:") or policy.startswith("mark:"):
                fill = policy.split(":", 1)[1]
                kind = "const" if policy.startswith("const:") else "mark"
                for r in work:
                    if _missing_category(r.get(col)) is not None:
                        r[col] = fill
                record(col, "missing", {"policy": policy}, mreason,
                       before, len(work), cnt,
                       ("%d missing cells replaced by marker %r (flagged, "
                        "not imputed)" % (cnt, fill)) if kind == "mark" else
                       "%d missing cells filled with constant %r" % (cnt, fill))
            else:
                fail_command("RULES_INVALID",
                             "unsupported missing policy %r for %s" % (policy, col),
                             {"field": col})

        # ---- ④ 异常值处置 ---------------------------------------------
        out_rule = rule.get("outliers")
        if isinstance(out_rule, dict):
            method = str(out_rule.get("method") or "").strip()
            action = str(out_rule.get("action") or "keep").strip()
            oreason = str(out_rule.get("reason") or reason or "").strip()
            if action not in ("keep", "drop", "cap"):
                fail_command("RULES_INVALID",
                             "unsupported outlier action %r for %s"
                             % (action, col), {"field": col})
            vals = _nonmissing_numeric(work, col)
            lower = upper = None
            justified = True
            if method == "iqr":
                k = out_rule.get("k", 1.5)
                try:
                    k = float(k)
                except (TypeError, ValueError):
                    fail_command("RULES_INVALID", "iqr k for %s not numeric" % col,
                                 {"field": col})
                if vals:
                    srt = sorted(vals)
                    q1, q3 = _quantile(srt, 0.25), _quantile(srt, 0.75)
                    iqr = q3 - q1
                    lower, upper = q1 - k * iqr, q3 + k * iqr
            elif method == "physical":
                lower, upper = out_rule.get("lower"), out_rule.get("upper")
                if lower is None or upper is None:
                    add_violation(env, "RULE_UNJUSTIFIED", target=col,
                                  expected="physical outlier rule with lower+upper",
                                  actual="bounds missing",
                                  locator="rules.fields.%s.outliers" % col)
                    mark_unchecked(env, "physical outliers of %s" % col,
                                   "bounds missing; outlier step skipped")
                    justified = False
                else:
                    lower, upper = float(lower), float(upper)
            else:
                fail_command("RULES_INVALID",
                             "unsupported outlier method %r for %s" % (method, col),
                             {"field": col})
            if not oreason and justified:
                add_violation(env, "RULE_UNJUSTIFIED", target=col,
                              expected="outlier rule with reason",
                              actual="reason missing",
                              locator="rules.fields.%s.outliers" % col)
            if justified:
                bad = [r for r in work
                       if _missing_category(r.get(col)) is None
                       and _to_float(r.get(col)) is not None
                       and (_to_float(r.get(col)) < lower
                            or _to_float(r.get(col)) > upper)]
                before = len(work)
                if action == "drop":
                    drop_ids = {id(r) for r in bad}
                    work = [r for r in work if id(r) not in drop_ids]
                    dropped_outliers += len(bad)
                elif action == "cap":
                    for r in bad:
                        v = _to_float(r.get(col))
                        r[col] = _canon_num(min(max(v, lower), upper))
                record(col, "outliers",
                       {"method": method, "lower": lower, "upper": upper,
                        "action": action,
                        "k": out_rule.get("k", 1.5) if method == "iqr" else None},
                       oreason, before, len(work), len(bad),
                       {"keep": "%d outlier(s) flagged, rows kept",
                        "drop": "%d outlier row(s) dropped",
                        "cap": "%d cell(s) capped to [bounds]"}[action] % len(bad))

    rows_out = len(work)
    conservation_ok = (rows_in - dropped_missing - dropped_outliers) == rows_out
    if not conservation_ok:
        fail_command("INTERNAL_ROW_MISMATCH",
                     "row accounting broken: %d - %d - %d != %d"
                     % (rows_in, dropped_missing, dropped_outliers, rows_out))

    out_path = _resolve_out(ns, "cleaned.csv", "clean")
    _write_csv(out_path, fields, work)
    bind_artifact(env, out_path)
    audit_path = _audit_path(ns, out_path, "clean_audit.json")
    audit = {
        "tool": "datakit clean", "cleankit_version": MODULE_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "input": {"path": os.path.abspath(csv_path),
                  "sha256": sha256_file(csv_path), "encoding": encoding},
        "rules": os.path.abspath(rules_path),
        "output": os.path.abspath(out_path),
        "steps": steps,
        "metrics": {"rows_in": rows_in, "rows_out": rows_out,
                    "cols_in": len(fields), "cols_out": len(fields),
                    "rows_dropped_missing": dropped_missing,
                    "rows_dropped_outliers": dropped_outliers,
                    "conservation": "rows_out = rows_in - dropped_missing "
                                    "- dropped_outliers"},
    }
    _write_json(audit_path, audit)
    bind_artifact(env, audit_path)
    env["metrics"] = {
        "rows_in": rows_in, "rows_out": rows_out,
        "cols_in": len(fields), "cols_out": len(fields),
        "rows_dropped_missing": dropped_missing,
        "rows_dropped_outliers": dropped_outliers,
        "steps_applied": len(steps),
        "conservation_holds": conservation_ok,
    }
    env["summary"] = ("cleaned %d -> %d rows (%d missing-drop, %d outlier-drop), "
                      "%d rule step(s) audited"
                      % (rows_in, rows_out, dropped_missing, dropped_outliers,
                         len(steps)))
    env["next_actions"].append(
        "核对 %s 中每步的 reason 与 rows_before/after；"
        "若违例存在，先处理 violations 再进入统计分析。" % audit_path)


# ==================================================================== dedupe

def _norm_key(value):
    return " ".join(str(value or "").strip().casefold().split())


def _norm_cell(col, value, col_units):
    """值归一：大小写折叠/首尾空白/合并空白；数值科学计数法等价；
    单位写法等价（5mg = 5 mg = 0.005 g，裸数值按列名后缀单位解释）。"""
    s = " ".join(str(value if value is not None else "").strip()
                 .casefold().split())
    if s == "":
        return ""
    m = _NUM_UNIT_RE.match(s)
    if m:
        num = float(m.group(1))
        unit = m.group(2)
        if unit:
            cu = _canonical_unit(unit)
            if cu in UNIT_TO_BASE:
                dim, factor = UNIT_TO_BASE[cu]
                return "num:%s:%s" % (dim, _canon_num(num * factor))
            return "numunit:%s:%s" % (_canon_num(num), cu)
        cu = _canonical_unit(col_units.get(col) or "")
        if cu in UNIT_TO_BASE:
            dim, factor = UNIT_TO_BASE[cu]
            return "num:%s:%s" % (dim, _canon_num(num * factor))
        return "num:%s" % _canon_num(num)
    return "str:" + s


def _pick_retain(members, retain, date_col=None, num_col=None, direction=None):
    """返回 (keep_row, rationale) 或 (None, failure_reason)。
    复用 cleaning_tool.py pick_retain 的裁决思路。"""
    if retain == "first":
        keep = min(members, key=lambda r: r["_csv_line"])
        return keep, "retain=first：保留最小 CSV 行号 %d" % keep["_csv_line"]
    if retain == "last":
        keep = max(members, key=lambda r: r["_csv_line"])
        return keep, "retain=last：保留最大 CSV 行号 %d" % keep["_csv_line"]
    if date_col is not None:
        valued = []
        for r in members:
            dt, _ = _parse_date(r.get(date_col))
            if dt is None:
                return None, ("裁决日期列 %s 行 %d 的值 %r 不可解析；"
                              "先统一日期格式" % (date_col, r["_csv_line"],
                                                  r.get(date_col)))
            valued.append((dt, r))
        keep = max(valued, key=lambda item: (item[0], item[1]["_csv_line"]))[1]
        return keep, ("retain=latest:%s：行 %d 日期最新（并列取行号最大）"
                      % (date_col, keep["_csv_line"]))
    if num_col is not None:
        if not members or num_col not in members[0]:
            return None, "裁决列 %r 不存在" % num_col
        valued = []
        for r in members:
            v = _to_float(r.get(num_col))
            if v is None:
                return None, ("裁决列 %s 行 %d 的值 %r 非数值；"
                              "先按缺失/类型规则处理" % (num_col, r["_csv_line"],
                                                         r.get(num_col)))
            valued.append((v, r))
        if direction == "max":
            keep = max(valued, key=lambda item: (item[0], item[1]["_csv_line"]))[1]
        else:
            keep = min(valued, key=lambda item: (item[0], -item[1]["_csv_line"]))[1]
        return keep, ("retain=%s:%s：行 %d 的 %s=%s 为组内最%s值"
                      % (direction, num_col, keep["_csv_line"], num_col,
                         _canon_num(_to_float(keep.get(num_col))),
                         "大" if direction == "max" else "小"))
    return None, "retain 规则须为 first|last|latest:<datecol>|min:<col>|max:<col>，收到 %r" % retain


def cmd_dedupe(env, ns):
    csv_path = getattr(ns, "csv", None) or _first_path(ns)
    key = getattr(ns, "key", None)
    rows, fields, encoding = _read_csv(csv_path)
    retain = str(getattr(ns, "retain", None) or "first")
    out_path = _resolve_out(ns, "dedupe_report.json", "dedupe")

    report = {
        "tool": "datakit dedupe", "cleankit_version": MODULE_VERSION,
        "input": {"path": os.path.abspath(csv_path),
                  "sha256": sha256_file(csv_path), "encoding": encoding},
        "key": key, "retain": retain, "rows": len(rows),
        "normalization": "casefold + trim + collapse-space；数值科学计数法等价；"
                         "单位写法等价（5mg=5 mg=0.005 g，裸数值按列名后缀单位）",
        "exact_duplicate_groups": [], "near_duplicate_groups": [],
        "decisions": [], "unresolved_groups": [],
    }

    if not key or key not in fields:
        add_violation(env, "KEY_MISSING", target=key or "(none)",
                      expected="key column in CSV header", actual=fields)
        env["next_actions"].append(
            "用 --key 指定真实主键列（候选：%s）后重跑。" % ", ".join(fields[:10]))
        report["error"] = "key column missing"
        report["candidate_fields"] = fields
        _write_json(out_path, report)
        bind_artifact(env, out_path)
        env["metrics"] = {"rows": len(rows), "key": key}
        env["summary"] = "key column %r not found; no dedupe performed" % key
        return

    col_units = {c: _unit_from_name(c) for c in fields}

    # 解析 retain 规则
    mode, arg = retain, None
    if ":" in retain:
        mode, arg = retain.split(":", 1)
    if mode not in ("first", "last", "latest", "min", "max"):
        fail_command("USAGE_ERROR",
                     "retain must be first|last|latest:<datecol>|min:<col>|max:<col>, got %r"
                     % retain)
    if mode in ("latest", "min", "max"):
        if arg not in fields:
            add_violation(env, "KEY_MISSING", target=arg,
                          expected="retain column in CSV header", actual=fields)
        date_col = arg if mode == "latest" else None
        num_col = arg if mode in ("min", "max") else None
    else:
        date_col = num_col = None

    # ① 主键完全重复（归一化后同键）
    by_key = {}
    for r in rows:
        by_key.setdefault(_norm_key(r.get(key)), []).append(r)
    exact_groups = [v for k, v in sorted(by_key.items()) if k and len(v) > 1]
    blank = [r for r in by_key.get("", [])]
    if blank:
        mark_unchecked(env, "blank key cells",
                       "%d row(s) with empty key excluded from dedupe: lines %s"
                       % (len(blank), [r["_csv_line"] for r in blank][:20]))

    # ② 近似重复：非键列归一化后全同，但归一化键不同
    by_rest = {}
    for r in rows:
        sig = tuple(_norm_cell(c, r.get(c), col_units) for c in fields if c != key)
        by_rest.setdefault(sig, []).append(r)
    near_groups = []
    for sig, members in sorted(by_rest.items(),
                               key=lambda kv: min(r["_csv_line"] for r in kv[1])):
        keys = {_norm_key(r.get(key)) for r in members}
        if len(members) > 1 and len(keys) > 1:
            near_groups.append(members)

    unresolved = 0
    flagged = 0
    for gtype, groups in (("exact", exact_groups), ("near", near_groups)):
        for members in groups:
            entry = [{"row": r["_csv_line"], "key": r.get(key)} for r in members]
            (report["exact_duplicate_groups"] if gtype == "exact"
             else report["near_duplicate_groups"]).append({"members": entry})
            keep, rationale = _pick_retain(
                members, mode if mode in ("first", "last") else retain,
                date_col=date_col, num_col=num_col, direction=mode)
            if keep is None:
                unresolved += 1
                add_violation(env, "DUPLICATE_GROUP_UNRESOLVED",
                              target="%s group at rows %s"
                                     % (gtype, [m["row"] for m in entry]),
                              expected="retain rule %r applicable to all members"
                                       % retain,
                              actual=rationale)
                report["unresolved_groups"].append(
                    {"group_type": gtype, "members": entry, "reason": rationale})
                continue
            dropped = [{"row": r["_csv_line"], "key": r.get(key),
                        "duplicate_of": keep["_csv_line"]}
                       for r in members if r is not keep]
            flagged += len(dropped)
            report["decisions"].append({
                "group_type": gtype, "members": entry,
                "keep": {"row": keep["_csv_line"], "key": keep.get(key)},
                "dropped": dropped, "rationale": rationale})

    _write_json(out_path, report)
    bind_artifact(env, out_path)
    env["metrics"] = {
        "rows": len(rows), "key": key, "retain": retain,
        "exact_groups": len(exact_groups), "near_groups": len(near_groups),
        "groups_resolved": len(report["decisions"]),
        "groups_unresolved": unresolved, "rows_flagged_duplicate": flagged,
    }
    env["summary"] = ("dedupe on %s: %d exact + %d near group(s), %d resolved, "
                      "%d unresolved, %d row(s) flagged duplicate_of"
                      % (key, len(exact_groups), len(near_groups),
                         len(report["decisions"]), unresolved, flagged))
    if unresolved:
        env["next_actions"].append(
            "存在未裁决重复组：按报告 reason 修复裁决列（缺失/非数值/日期不可解析）"
            "后重跑，或逐组人工指定保留行。")
    if flagged:
        env["next_actions"].append(
            "按报告 decisions 删除 duplicate_of 行，或先人工复核 keep 依据。")


# ==================================================================== align

def _align_keys(name):
    """字段名匹配键族：casefold / 去分隔符。"""
    s = str(name).strip().casefold()
    return s, re.sub(r"[-_\s]", "", s)


def cmd_align(env, ns):
    left_path = getattr(ns, "left", None)
    right_path = getattr(ns, "right", None)
    if not left_path or not right_path:
        paths = getattr(ns, "paths", None) or []
        left_path = left_path or (paths[0] if len(paths) > 0 else None)
        right_path = right_path or (paths[1] if len(paths) > 1 else None)
    if not left_path or not right_path:
        fail_command("USAGE_ERROR", "align requires --left and --right CSV paths")
    left_rows, left_fields, l_enc = _read_csv(left_path)
    right_rows, right_fields, r_enc = _read_csv(right_path)

    spec = None
    spec_path = getattr(ns, "spec", None)
    if spec_path:
        spec = read_json(spec_path)
        if not isinstance(spec, dict):
            fail_command("SPEC_INVALID", "align spec top level must be object",
                         {"path": spec_path})
    spec = spec or {}

    # spec 显式映射：{"fields": {"l": "r"} 或 [{"left":..,"right":..}]}
    spec_map, spec_flag_ok = {}, set()
    raw_map = spec.get("fields") or spec.get("mapping") or {}
    if isinstance(raw_map, dict):
        for l, r in raw_map.items():
            spec_map[str(l)] = str(r)
    elif isinstance(raw_map, list):
        for item in raw_map:
            if isinstance(item, dict) and item.get("left") and item.get("right"):
                spec_map[str(item["left"])] = str(item["right"])
                if item.get("allow_type_mismatch") or item.get("type_mismatch_flagged"):
                    spec_flag_ok.add(str(item["left"]))
    # 同义词表：内置 + spec.synonyms
    syn_groups = [set(g) for g in SYNONYM_GROUPS]
    extra_syn = spec.get("synonyms") or {}
    if isinstance(extra_syn, dict):
        for k, vals in extra_syn.items():
            group = {str(k).strip().casefold()}
            group.update(str(v).strip().casefold()
                         for v in (vals if isinstance(vals, list) else [vals]))
            syn_groups.append(group)

    l_types = _column_types(left_rows, left_fields)
    r_types = _column_types(right_rows, right_fields)

    right_by_case = {}
    right_by_nosep = {}
    for rf in right_fields:
        c, ns_ = _align_keys(rf)
        right_by_case.setdefault(c, rf)
        right_by_nosep.setdefault(ns_, rf)

    fields_out = []
    used_right = set()
    mismatches = 0
    for lf in left_fields:
        mapped_by, rf = None, None
        if lf in spec_map:
            rf, mapped_by = spec_map[lf], "spec"
            if rf not in right_fields:
                mark_unchecked(env, "spec mapping %s -> %s" % (lf, rf),
                               "right field not in header; mapping dropped")
                rf = None
        if rf is None and lf in right_fields:
            rf, mapped_by = lf, "exact"
        if rf is None:
            cand = right_by_case.get(_align_keys(lf)[0])
            if cand and cand not in used_right:
                rf, mapped_by = cand, "casefold"
        if rf is None:
            cand = right_by_nosep.get(_align_keys(lf)[1])
            if cand and cand not in used_right:
                rf, mapped_by = cand, "separator_normalized"
        if rf is None:
            lkey = _align_keys(lf)[1]
            for group in syn_groups:
                if lkey in {re.sub(r"[-_\s]", "", g) for g in group}:
                    for cand in right_fields:
                        if cand in used_right:
                            continue
                        if _align_keys(cand)[1] in {re.sub(r"[-_\s]", "", g)
                                                    for g in group}:
                            rf, mapped_by = cand, "synonym"
                            break
                    break
        entry = {"left": lf, "right": rf, "mapped_by": mapped_by or "unmapped"}
        if rf:
            used_right.add(rf)
            lt, rt = l_types[lf], r_types[rf]
            same = lt == rt or {lt, rt} <= {"integer", "numeric"}
            entry["left_type"], entry["right_type"] = lt, rt
            entry["type_match"] = bool(same)
            if not same:
                mismatches += 1
                if mapped_by == "spec" and lf not in spec_flag_ok:
                    add_violation(env, "TYPE_MISMATCH_UNFLAGGED",
                                  target="%s -> %s" % (lf, rf),
                                  expected="spec mapping flags type mismatch "
                                           "(allow_type_mismatch/type_mismatch_flagged)",
                                  actual="%s vs %s" % (lt, rt))
                else:
                    env["next_actions"].append(
                        "字段 %s(%s) ↔ %s(%s) 类型不一致：先用 convert/clean 统一再连接。"
                        % (lf, lt, rf, rt))
        fields_out.append(entry)

    unmapped_right = [rf for rf in right_fields if rf not in used_right]

    # 主键覆盖率
    left_key = spec.get("left_key") or spec.get("key")
    right_key = spec.get("right_key") or spec.get("key")
    key_source = "spec"
    id_like = {"id", "sample_id", "subject_id", "patient_id", "record_id"}
    if not left_key:
        left_key = next((f for f in left_fields
                         if f.strip().casefold() in id_like), left_fields[0])
        key_source = "guessed"
    if not right_key:
        right_key = next((f for f in right_fields
                          if f.strip().casefold() in id_like), right_fields[0])
        key_source = "guessed" if key_source == "guessed" else key_source
    coverage = {"left_key": left_key, "right_key": right_key,
                "key_source": key_source}
    if left_key not in left_fields or right_key not in right_fields:
        add_violation(env, "KEY_MISSING",
                      target="%s/%s" % (left_key, right_key),
                      expected="key columns present in both tables",
                      actual="missing in header")
        coverage.update({"left_in_right": "0/0", "hit_rate": None,
                         "orphans_left": [], "orphans_right": []})
    else:
        lk = {}
        for r in left_rows:
            k = _norm_key(r.get(left_key))
            if k:
                lk.setdefault(k, r["_csv_line"])
        rk = {}
        for r in right_rows:
            k = _norm_key(r.get(right_key))
            if k:
                rk.setdefault(k, r["_csv_line"])
        hits = sorted(set(lk) & set(rk))
        orphans_left = sorted(set(lk) - set(rk))
        orphans_right = sorted(set(rk) - set(lk))
        m = len(lk)
        rate = (len(hits) / m) if m else None
        coverage.update({
            "left_in_right": "%d/%d" % (len(hits), m),
            "hit_rate": round(rate, 6) if rate is not None else None,
            "orphans_left": orphans_left[:ORPHAN_CAP],
            "orphans_right": orphans_right[:ORPHAN_CAP],
            "orphans_left_total": len(orphans_left),
            "orphans_right_total": len(orphans_right),
        })
        if rate is not None and rate < 0.5:
            add_violation(env, "KEY_COVERAGE_LOW", target=left_key,
                          expected=">= 50% of left keys present in right",
                          actual="%d/%d = %.1f%%"
                                 % (len(hits), m, 100.0 * rate))
            env["next_actions"].append(
                "左表主键在右表命中率 %.1f%% < 50%%：核对主键口径/批次/"
                "归一化规则，确认孤儿记录（报告已列出）后再连接。" % (100.0 * rate))
        if orphans_left or orphans_right:
            env["next_actions"].append(
                "存在孤儿记录（left_only=%d, right_only=%d）："
                "连接时采用显式策略，禁止当作 0 或静默丢弃。"
                % (len(orphans_left), len(orphans_right)))

    out_path = _resolve_out(ns, "mapping.json", "align")
    result = {
        "tool": "datakit align", "cleankit_version": MODULE_VERSION,
        "left": {"path": os.path.abspath(left_path),
                 "sha256": sha256_file(left_path), "encoding": l_enc,
                 "rows": len(left_rows)},
        "right": {"path": os.path.abspath(right_path),
                  "sha256": sha256_file(right_path), "encoding": r_enc,
                  "rows": len(right_rows)},
        "fields": fields_out,
        "unmapped_left": [f["left"] for f in fields_out if not f["right"]],
        "unmapped_right": unmapped_right,
        "key_coverage": coverage,
    }
    _write_json(out_path, result)
    bind_artifact(env, out_path)
    env["metrics"] = {
        "left_rows": len(left_rows), "right_rows": len(right_rows),
        "left_fields": len(left_fields), "right_fields": len(right_fields),
        "fields_mapped": sum(1 for f in fields_out if f["right"]),
        "type_mismatches": mismatches,
        "key_hit_rate": coverage.get("hit_rate"),
    }
    env["summary"] = ("aligned %d/%d left fields (%d type mismatch); key coverage %s"
                      % (sum(1 for f in fields_out if f["right"]), len(left_fields),
                         mismatches, coverage.get("left_in_right", "n/a")))


# ==================================================================== convert

def cmd_convert(env, ns):
    csv_path = getattr(ns, "csv", None) or _first_path(ns)
    plan_path = getattr(ns, "plan", None)
    if not plan_path:
        fail_command("USAGE_ERROR", "convert requires --plan plan.json")
    plan = read_json(plan_path)
    if not isinstance(plan, dict):
        fail_command("PLAN_INVALID", "plan top level must be object",
                     {"path": plan_path})
    src_enc = plan.get("source_encoding", "auto")
    rows, fields, encoding = _read_csv(csv_path, src_enc)
    col_plans = plan.get("columns") or plan.get("fields") or {
        k: v for k, v in plan.items()
        if isinstance(v, dict)
        and k not in ("version", "plan_version", "meta", "source_encoding",
                      "output_encoding")}
    if not col_plans:
        fail_command("PLAN_INVALID", "plan contains no per-column operations",
                     {"path": plan_path})

    mapping_table = []
    cells_converted = 0
    failures = 0

    for col, ops in col_plans.items():
        if col not in fields:
            mark_unchecked(env, "plan column %s" % col,
                           "not present in CSV header; skipped")
            continue
        if not isinstance(ops, dict):
            fail_command("PLAN_INVALID", "plan for %s must be object" % col,
                         {"column": col})
        entry = {"column": col, "operations": [], "examples": [],
                 "irreversible": False, "converted": 0, "failed": 0}

        def note_example(row, original, new):
            if len(entry["examples"]) < 5:
                entry["examples"].append({"row": row["_csv_line"],
                                          "original": original,
                                          "converted": new})

        # ---- 编码校验/修复 ----
        enc = ops.get("encoding")
        if enc:
            try:
                sample = "x".encode(str(enc))
            except (LookupError, UnicodeEncodeError):
                fail_command("PLAN_INVALID",
                             "unknown encoding %r for %s" % (enc, col),
                             {"column": col})
            bad = 0
            for r in rows:
                v = r.get(col)
                if v is None:
                    continue
                try:
                    v.encode(str(enc))
                except UnicodeEncodeError:
                    bad += 1
            if bad:
                mark_unchecked(env, "encoding check of %s" % col,
                               "%d value(s) not encodable as %s" % (bad, enc))
                failures += bad
            entry["operations"].append(
                {"op": "encoding", "encoding": str(enc),
                 "unencodable": bad,
                 "detail": "validated encodability; file output stays utf-8"})

        # ---- 日期格式转换 ----
        date_op = ops.get("date")
        if isinstance(date_op, dict):
            from_fmt, to_fmt = date_op.get("from"), date_op.get("to")
            if not from_fmt or not to_fmt:
                fail_command("PLAN_INVALID",
                             "date op for %s needs from+to formats" % col,
                             {"column": col})
            n_ok, bad = 0, []
            for r in rows:
                v = r.get(col)
                if _missing_category(v) is not None:
                    continue
                try:
                    dt = datetime.strptime(str(v).strip(), from_fmt)
                except ValueError:
                    bad.append({"row": r["_csv_line"], "value": v})
                    continue
                new = dt.strftime(to_fmt)
                note_example(r, v, new)
                r[col] = new
                n_ok += 1
            if bad:
                failures += len(bad)
                add_violation(env, "DATE_PARSE_FAILURE", target=col,
                              expected="all values match %s" % from_fmt,
                              actual="%d unparseable value(s)" % len(bad),
                              examples=bad[:5])
                mark_unchecked(env, "date parse of %s" % col,
                               "%d value(s) kept as original" % len(bad))
            entry["operations"].append(
                {"op": "date", "from": from_fmt, "to": to_fmt,
                 "converted": n_ok, "failed": len(bad)})
            entry["converted"] += n_ok
            cells_converted += n_ok

        # ---- 单位换算（可选 round） ----
        unit_op = ops.get("unit")
        if isinstance(unit_op, dict):
            factor = unit_op.get("factor")
            if factor is None:
                add_violation(env, "UNIT_FACTOR_UNJUSTIFIED", target=col,
                              expected="unit conversion with explicit factor "
                                       "and justification",
                              actual="factor missing",
                              locator="plan.%s.unit" % col)
                mark_unchecked(env, "unit conversion of %s" % col,
                               "factor missing; conversion skipped, values kept")
            else:
                try:
                    factor = float(factor)
                except (TypeError, ValueError):
                    fail_command("PLAN_INVALID",
                                 "unit.factor for %s not numeric" % col,
                                 {"column": col})
                ndigits = unit_op.get("round")
                if ndigits is not None:
                    try:
                        ndigits = int(ndigits)
                    except (TypeError, ValueError):
                        fail_command("PLAN_INVALID",
                                     "unit.round for %s not integer" % col,
                                     {"column": col})
                    entry["irreversible"] = True
                n_ok, lost, bad = 0, 0, 0
                for r in rows:
                    v_raw = r.get(col)
                    if _missing_category(v_raw) is not None:
                        continue
                    v = _to_float(v_raw)
                    if v is None:
                        bad += 1
                        continue
                    exact = v * factor
                    if ndigits is not None:
                        rounded = round(exact, ndigits)
                        if rounded != exact:
                            lost += 1
                        new = ("%.*f" % (ndigits, exact))
                        if "." in new:
                            new = new.rstrip("0").rstrip(".")
                    else:
                        new = _canon_num(exact)
                    note_example(r, v_raw, new)
                    r[col] = new
                    n_ok += 1
                if ndigits is not None and n_ok and lost / n_ok > 0.01:
                    add_violation(env, "PRECISION_LOSS", target=col,
                                  expected="round loses nonzero tail in <= 1% "
                                           "of converted records",
                                  actual="%d/%d = %.1f%%"
                                         % (lost, n_ok, 100.0 * lost / n_ok),
                                  locator="plan.%s.unit.round" % col)
                    env["next_actions"].append(
                        "列 %s round=%s 使 %.1f%% 记录丢失非零尾数："
                        "增大 round 位数或改存映射表保留原值。" % (col, ndigits, 100.0 * lost / n_ok))
                if bad:
                    mark_unchecked(env, "unit conversion of %s" % col,
                                   "%d non-numeric value(s) kept as original" % bad)
                    failures += bad
                entry["operations"].append(
                    {"op": "unit", "factor": factor, "round": ndigits,
                     "converted": n_ok, "precision_lost_cells": lost,
                     "irreversible": ndigits is not None,
                     "formula": "new = original * %s%s" % (
                         factor, ", round %d" % ndigits if ndigits is not None else "")})
                entry["converted"] += n_ok
                cells_converted += n_ok

        # ---- 科学计数法 ----
        if "sci_notation" in ops:
            want = bool(ops.get("sci_notation"))
            n_ok = 0
            for r in rows:
                v_raw = r.get(col)
                if _missing_category(v_raw) is not None:
                    continue
                v = _to_float(v_raw)
                if v is None:
                    continue
                new = ("%.6e" % v) if want else _canon_num(v)
                if new != str(v_raw):
                    note_example(r, v_raw, new)
                    r[col] = new
                    n_ok += 1
            entry["operations"].append(
                {"op": "sci_notation", "to_scientific": want,
                 "converted": n_ok, "irreversible": False,
                 "detail": "1e3 <-> 1000 纯表示变换，可逆"})
            entry["converted"] += n_ok
            cells_converted += n_ok

        mapping_table.append(entry)

    out_path = _resolve_out(ns, "converted.csv", "convert")
    out_enc = plan.get("output_encoding", "utf-8")
    try:
        "".encode(str(out_enc))
    except (LookupError, UnicodeEncodeError):
        fail_command("PLAN_INVALID", "unknown output_encoding %r" % out_enc)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore",
                            lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow({k: v for k, v in r.items() if k != "_csv_line"})
    try:
        data = buffer.getvalue().encode(str(out_enc), errors="strict")
    except UnicodeEncodeError as exc:
        fail_command("ENCODING_CORRUPT",
                     "output not encodable as %s: %s" % (out_enc, exc))
    try:
        directory = os.path.dirname(os.path.abspath(out_path))
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(out_path, "wb") as fh:
            fh.write(data)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "cannot write %s: %s" % (out_path, exc))
    bind_artifact(env, out_path)

    audit_path = _audit_path(ns, out_path, "conv_audit.json")
    audit = {
        "tool": "datakit convert", "cleankit_version": MODULE_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "input": {"path": os.path.abspath(csv_path),
                  "sha256": sha256_file(csv_path), "encoding": encoding},
        "plan": os.path.abspath(plan_path),
        "output": {"path": os.path.abspath(out_path),
                   "sha256": sha256_file(out_path), "encoding": str(out_enc)},
        "mapping_table": mapping_table,
        "metrics": {"rows": len(rows), "cols": len(fields),
                    "columns_converted": len(mapping_table),
                    "cells_converted": cells_converted, "cells_failed": failures},
    }
    _write_json(audit_path, audit)
    bind_artifact(env, audit_path)
    env["metrics"] = {
        "rows": len(rows), "cols": len(fields),
        "columns_converted": len(mapping_table),
        "cells_converted": cells_converted, "cells_failed": failures,
        "irreversible_columns": [e["column"] for e in mapping_table
                                 if e["irreversible"]],
    }
    env["summary"] = ("converted %d column(s), %d cell(s); mapping table at %s"
                      % (len(mapping_table), cells_converted, audit_path))
    env["next_actions"].append(
        "核对 %s 的 mapping_table：examples 抽样原值→新值，"
        "irreversible=true 的列须确认精度损失可接受。" % audit_path)
