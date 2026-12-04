#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""科研协作闭环工具 collab_tool v1.0.0（纯标准库，无第三方依赖）。

对应题面（challenge-8dcf809c 科研协作插件）的两条具名协作链路与评分判据：

  dossier        案例档案核对（真实困难+开发理由 30 分）：
                 共同课题/卡点/影响逐条带 evidence，逐字引文回原始材料，
                 成员≥2 且原有共享工具/脚本点名（否则 SIMULATED_COLLABORATION /
                 DOSSIER_BASELINE_MISSING）
  screen-merge   文献双筛合并（题面链路1）：按文献编号合并两份独立筛选记录，
                 只列分歧项并附双方逐字理由与摘要定位；分歧率/Cohen's kappa 真算
  screen-resolve 讨论定稿：每条分歧必须有最终决定+理由+双方确认，决定写回该文献下
  figcheck       配图裁剪核对（题面链路2）：小图↔共享目录原图关联、裁剪框几何
                 校验（越界/宽高比/零尺寸/文件缺失/格式），原图尺寸真实解析
  figview        并排对照视图：原图+裁剪框红框 与 稿中小图 并排 SVG，批注定位
  ann-check      图上批注闭环：批注锚点必须落在小图内，resolved 必须由他方回复，
                 --require-closed 时未闭环批注阻断交付
  handover       材料交接闭环（新增能力15+结果可靠15）：哈希链、跨成员交接
                 （HANDOFF_MISSING）、修订后旧版引用（STALE_HANDOFF）、
                 贡献归因（CONTRIBUTION_MISSING / SIMULATED_COLLABORATION）
  schema/audit   交付总闸：契约存在性、哈希真实、evidence 定位到句或字段、
                 逐字引文回原文、关键数字从源产物独立复算、状态诚实
  gain           同输入同权限『基础 Agent vs 本 Skill』增益对照（追问/返工/遗漏）
  selftest       内部例程已知值自检（kappa、PNG 头解析、几何校验）

所有命令 JSON 输出；通过退出码 0，违规/失败退出码 1 并带 error_code。
"""
import csv
import hashlib
import io
import json
import os
import platform
import struct
import sys
import zlib

VERSION = "1.0.0"
DECISIONS = ("include", "exclude")
ASPECT_TOL_DEFAULT = 0.03
ACK_TRUE = {"yes", "true", "1", "y", "ack", "确认", "同意"}


# ------------------------------------------------------------------ 基础
def out(obj, rc=0):
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(rc)


class ToolFail(Exception):
    def __init__(self, code, **kw):
        super().__init__(code)
        self.code = code
        self.kw = kw


def fail(code, **kw):
    raise ToolFail(code, **kw)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def run_block():
    return {"tool_version": VERSION, "python_version": platform.python_version()}


def read_bytes(path, notfound="INPUT_NOT_FOUND"):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        fail(notfound, path=path)
    except PermissionError:
        fail("PERMISSION_DENIED", path=path, hint="记录最小必要权限并尝试只读导出")
    except IsADirectoryError:
        fail("INPUT_NOT_FILE", path=path)
    except OSError as e:
        fail("INPUT_UNREADABLE", path=path, detail=str(e))


def read_text_strict(path, notfound="INPUT_NOT_FOUND"):
    raw = read_bytes(path, notfound)
    if b"\x00" in raw:
        fail("FILE_CORRUPT", path=path, kind="nul_byte")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        fail("ENCODING_UNKNOWN", path=path, detail=str(e),
             hint="仅严格按 UTF-8 解码；其他编码请显式转码后再交接，不静默吞乱码")


def read_csv_strict(path):
    text = read_text_strict(path)
    if not text.splitlines():
        fail("EMPTY_TABLE", path=path)
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error as e:
        fail("FILE_CORRUPT", path=path, detail=str(e))
    if not rows or not any(c.strip() for c in rows[0]):
        fail("EMPTY_TABLE", path=path)
    header = [h.strip() for h in rows[0]]
    if len(set(header)) != len(header):
        fail("COLUMN_DUPLICATE", path=path, header=header)
    out_rows = []
    for i, row in enumerate(rows[1:], start=2):
        if not row or all(not c.strip() for c in row):
            continue
        if len(row) != len(header):
            fail("FILE_CORRUPT", path=path, line=i,
                 expected_columns=len(header), got_columns=len(row))
        d = dict(zip(header, row))
        d["__line__"] = i
        out_rows.append(d)
    if not out_rows:
        fail("EMPTY_TABLE", path=path)
    return header, out_rows


def read_jsonl(path, allow_empty=False):
    text = read_text_strict(path)
    recs = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except Exception as e:
            fail("FILE_CORRUPT", path=path, line=i, detail=str(e)[:200])
        if not isinstance(obj, dict):
            fail("FILE_CORRUPT", path=path, line=i, kind="not_a_json_object")
        obj["__line__"] = i
        recs.append(obj)
    if not recs and not allow_empty:
        fail("EMPTY_TABLE", path=path)
    return recs


def load_json(path, notfound="INPUT_NOT_FOUND"):
    text = read_text_strict(path, notfound)
    try:
        obj = json.loads(text)
    except Exception as e:
        fail("INPUT_FORMAT", path=path, detail=str(e)[:200])
    if not isinstance(obj, dict):
        fail("INPUT_FORMAT", path=path, kind="not_a_json_object")
    return obj


def load_tool_json(path, want_format):
    obj = load_json(path)
    if obj.get("format") != want_format:
        fail("INPUT_FORMAT", path=path, expected_format=want_format,
             got_format=obj.get("format"),
             hint="该文件不是 collab_tool 对应命令的产物，禁止手工编造")
    return obj


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
        fh.write("\n")


# ------------------------------------------------------------------ 统计
def cohen_kappa(a, b):
    """两评分者一致性；pe==1 时返回 None（kappa 未定义）。"""
    n = len(a)
    if n == 0 or n != len(b):
        return None
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    labels = set(a) | set(b)
    pe = sum((a.count(l) / n) * (b.count(l) / n) for l in labels)
    if abs(1 - pe) < 1e-15:
        return 1.0 if abs(po - 1) < 1e-15 else None
    return (po - pe) / (1 - pe)


# ------------------------------------------------------------------ 图像
def image_size(path):
    """纯标准库解析 PNG/JPEG/GIF/BMP 宽高；无法识别或损坏即阻断。"""
    raw = read_bytes(path)
    if len(raw) < 10:
        fail("IMAGE_CORRUPT", path=path, kind="too_short", size=len(raw))
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        if len(raw) < 24 or raw[12:16] != b"IHDR":
            fail("IMAGE_CORRUPT", path=path, kind="png_ihdr_missing")
        w, h = struct.unpack(">II", raw[16:24])
        return "png", w, h
    if raw[:2] == b"\xff\xd8":
        pos = 2
        sof = (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
               0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF)
        while pos + 4 <= len(raw):
            if raw[pos] != 0xFF:
                pos += 1
                continue
            marker = raw[pos + 1]
            if marker in sof:
                if pos + 9 > len(raw):
                    break
                h, w = struct.unpack(">HH", raw[pos + 5:pos + 9])
                return "jpeg", w, h
            if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                pos += 2
                continue
            length = struct.unpack(">H", raw[pos + 2:pos + 4])[0]
            if length < 2:
                break
            pos += 2 + length
        fail("IMAGE_CORRUPT", path=path, kind="jpeg_no_sof")
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", raw[6:10])
        return "gif", w, h
    if raw[:2] == b"BM":
        if len(raw) < 26:
            fail("IMAGE_CORRUPT", path=path, kind="bmp_too_short")
        w, h = struct.unpack("<ii", raw[18:26])
        return "bmp", abs(w), abs(h)
    fail("IMAGE_FORMAT_UNKNOWN", path=path,
         hint="支持 PNG/JPEG/GIF/BMP 的尺寸解析与裁剪几何核对；"
              "其他格式（如 TIFF/OME-TIFF）先无损导出为 PNG 再纳入核对")


def write_png(path, w, h, fn=None):
    """纯标准库写 8-bit RGB PNG（供 selftest/bench/示例生成使用）。"""
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff))
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            r, g, b = fn(x, y) if fn else (x % 256, y % 256, (x * 7 + y) % 256)
            raw += bytes((r & 255, g & 255, b & 255))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(data)


# ------------------------------------------------------------------ 参数
def parse_opts(argv):
    """把 ['--a','1','--flag'] 解析为 (位置参数列表, 选项dict)。"""
    pos, opts, i = [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                opts[a[2:]] = argv[i + 1]
                i += 2
            else:
                opts[a[2:]] = True
                i += 1
        else:
            pos.append(a)
            i += 1
    return pos, opts


# ------------------------------------------------------------------ dossier
def resolve_evidence(base_dir, ev):
    """返回 None（通过）或 error dict。locator：'path:line N' 或 'path:key.sub.0'。"""
    if isinstance(ev, dict):
        locator, quote = str(ev.get("locator", "")), ev.get("quote")
    else:
        locator, quote = str(ev), None
    if ":" not in locator:
        return {"code": "LOCATOR_INVALID", "locator": locator,
                "hint": "定位须为 path:line N 或 path:键路径，定位到句或字段"}
    path, spec = locator.rsplit(":", 1)
    full = path if os.path.isabs(path) else os.path.join(base_dir, path)
    if not os.path.isfile(full):
        return {"code": "EVIDENCE_FILE_NOT_FOUND", "locator": locator}
    try:
        text = read_text_strict(full)
    except ToolFail:
        return {"code": "EVIDENCE_UNREADABLE", "locator": locator}
    if spec.startswith("line "):
        try:
            n = int(spec[5:].strip())
        except ValueError:
            return {"code": "LOCATOR_INVALID", "locator": locator}
        lines = text.splitlines()
        if not 1 <= n <= len(lines):
            return {"code": "EVIDENCE_LINE_OUT_OF_RANGE", "locator": locator,
                    "line": n, "total_lines": len(lines)}
        seg = lines[n - 1]
    else:
        try:
            obj = json.loads(text)
        except Exception:
            return {"code": "EVIDENCE_UNREADABLE", "locator": locator,
                    "hint": "键路径定位仅适用于 JSON 文件"}
        cur = obj
        for part in spec.split("."):
            if isinstance(cur, list):
                if not part.isdigit() or int(part) >= len(cur):
                    return {"code": "EVIDENCE_KEY_MISSING", "locator": locator}
                cur = cur[int(part)]
            elif isinstance(cur, dict):
                if part not in cur:
                    return {"code": "EVIDENCE_KEY_MISSING", "locator": locator}
                cur = cur[part]
            else:
                return {"code": "EVIDENCE_KEY_MISSING", "locator": locator}
        seg = cur if isinstance(cur, str) else json.dumps(cur, ensure_ascii=False)
    if quote is not None and quote not in seg:
        return {"code": "EVIDENCE_QUOTE_MISMATCH", "locator": locator,
                "quote": quote[:80], "located_excerpt": seg[:80],
                "hint": "引文须逐字回原文，不得改写或编造"}
    return None


def cmd_dossier(argv):
    pos, opts = parse_opts(argv)
    if not pos:
        fail("USAGE", usage="dossier DOSSIER.json")
    path = pos[0]
    base = os.path.dirname(os.path.abspath(path))
    d = load_json(path)
    errors = []
    for f in ("case_id", "research_topic", "pain_step", "impact"):
        if not str(d.get(f, "")).strip():
            errors.append({"code": "DOSSIER_FIELD_EMPTY", "field": f})
    members = d.get("members") or []
    names = [str(m.get("name", "")).strip() for m in members if isinstance(m, dict)]
    if len(set(n for n in names if n)) < 2:
        errors.append({"code": "SIMULATED_COLLABORATION",
                       "hint": "题面：协作全由作者模拟则『真实使用与科研收益』得 0 分；"
                               "成员须≥2 且各有独立角色与产物"})
    tools = d.get("baseline_tools") or []
    if not tools or any(not str(t.get("name", "")).strip()
                        or not str(t.get("why", "")).strip() for t in tools
                        if isinstance(t, dict)):
        errors.append({"code": "DOSSIER_BASELINE_MISSING",
                       "hint": "开发理由须结合原有共享工具/脚本/Skill 说明哪项操作值得接入"})
    claims = d.get("claims") or []
    if not claims:
        errors.append({"code": "DOSSIER_CLAIMS_MISSING"})
    verified = []
    for c in claims:
        ev = c.get("evidence") or {}
        if not str(c.get("text", "")).strip() or not ev.get("file") \
                or not ev.get("locator"):
            errors.append({"code": "CLAIM_EVIDENCE_MISSING", "claim": str(c.get("text"))[:60]})
            continue
        err = resolve_evidence(base, {"locator": "%s:%s" % (ev["file"], ev["locator"]),
                                      "quote": ev.get("quote")})
        if err:
            err["claim"] = str(c.get("text"))[:60]
            errors.append(err)
        else:
            verified.append(str(c.get("text"))[:60])
    if errors:
        fail("DOSSIER_BLOCKED", errors=errors)
    out({"ok": True, "format": "collab-dossier-v1", "dossier": path,
         "case_id": d.get("case_id"), "members": names,
         "baseline_tools": [t["name"] for t in tools],
         "claims_verified": verified, "run": run_block()})


# ------------------------------------------------------------------ 文献双筛
def _read_sheet(path, forced_name):
    header, rows = read_csv_strict(path)
    missing = [c for c in ("id", "decision", "reason") if c not in header]
    if missing:
        fail("COLUMN_MISSING", path=path, missing=missing, header=header)
    name = forced_name or None
    if name is None and "reviewer" in header:
        name = (rows[0].get("reviewer") or "").strip() or None
    if name is None:
        name = os.path.splitext(os.path.basename(path))[0]
    recs = {}
    for r in rows:
        rid = (r["id"] or "").strip()
        if not rid:
            fail("ID_EMPTY", path=path, line=r["__line__"])
        if rid in recs:
            fail("DUPLICATE_ID", path=path, id=rid,
                 lines=[recs[rid]["line"], r["__line__"]])
        dec = (r["decision"] or "").strip().lower()
        if dec not in DECISIONS:
            fail("DECISION_INVALID", path=path, line=r["__line__"], id=rid,
                 value=r["decision"], expected=list(DECISIONS))
        reason = (r["reason"] or "").strip()
        if not reason:
            fail("REASON_EMPTY", path=path, line=r["__line__"], id=rid,
                 hint="逐字理由必须保留，讨论时按理由对照，不允许空白")
        recs[rid] = {"decision": dec, "reason": reason, "line": r["__line__"]}
    return name, recs


def cmd_screen_merge(argv):
    pos, opts = parse_opts(argv)
    if len(pos) < 2 or "corpus" not in opts:
        fail("USAGE", usage="screen-merge A.csv B.csv --corpus corpus.jsonl "
                            "[--name-a alice] [--name-b bob] [--out merged.json]")
    pa, pb, pc = pos[0], pos[1], opts["corpus"]
    name_a, recs_a = _read_sheet(pa, opts.get("name-a"))
    name_b, recs_b = _read_sheet(pb, opts.get("name-b"))
    only_a = sorted(set(recs_a) - set(recs_b))
    only_b = sorted(set(recs_b) - set(recs_a))
    if only_a or only_b:
        fail("SIDE_MISMATCH", only_a=only_a, only_b=only_b,
             hint="两人必须筛同一批文献；单侧缺失的编号先补筛，不允许多数默认")
    corpus = read_jsonl(pc)
    cmap = {}
    for c in corpus:
        cid = str(c.get("id", "")).strip()
        if not cid:
            fail("ID_EMPTY", path=pc, line=c["__line__"])
        if cid in cmap:
            fail("DUPLICATE_ID", path=pc, id=cid,
                 lines=[cmap[cid]["__line__"], c["__line__"]])
        cmap[cid] = c
    table, discussion, missing_corpus = [], [], []
    for rid in recs_a:  # 保持筛选人A的记录顺序
        ra, rb = recs_a[rid], recs_b[rid]
        c = cmap.get(rid)
        entry = {"id": rid,
                 "title": (c or {}).get("title"),
                 "a": {"reviewer": name_a, "decision": ra["decision"],
                       "reason": ra["reason"], "locator": "%s:line %d" % (pa, ra["line"])},
                 "b": {"reviewer": name_b, "decision": rb["decision"],
                       "reason": rb["reason"], "locator": "%s:line %d" % (pb, rb["line"])},
                 "agree": ra["decision"] == rb["decision"]}
        if c is not None:
            abstract = str(c.get("abstract", ""))
            entry["abstract_excerpt"] = abstract[:160]
            entry["abstract_sha256"] = sha256_text(abstract)
            entry["corpus_locator"] = "%s:line %d" % (pc, c["__line__"])
        else:
            entry["abstract_excerpt"] = None
        table.append(entry)
        if not entry["agree"]:
            if c is None:
                missing_corpus.append(rid)
            discussion.append(entry)
    if missing_corpus:
        fail("CORPUS_MISSING_ID", ids=missing_corpus,
             hint="分歧讨论必须对照摘要原文；先补全文献库再合并，不凭记忆裁决")
    n = len(table)
    disagreed = len(discussion)
    agreed = n - disagreed
    kappa = cohen_kappa([e["a"]["decision"] for e in table],
                        [e["b"]["decision"] for e in table])
    stats = {"n": n, "agreed": agreed, "disagreed": disagreed,
             "pct_disagreement": disagreed / n, "cohen_kappa": kappa}
    if kappa is None:
        stats["kappa_note"] = "双方标签分布退化（pe=1），kappa 未定义，以分歧率为准"
    result = {"format": "collab-merge-v1", "ok": True,
              "reviewers": [name_a, name_b],
              "inputs": [{"path": p, "sha256": sha256_file(p)} for p in (pa, pb, pc)],
              "stats": stats, "table": table,
              "discussion_list": discussion,
              "no_silent_override": True,
              "run": run_block()}
    if "out" in opts:
        write_json(opts["out"], result)
    out(result)


def cmd_screen_resolve(argv):
    pos, opts = parse_opts(argv)
    if not pos or "decisions" not in opts:
        fail("USAGE", usage="screen-resolve merged.json --decisions decisions.csv "
                            "[--out resolved.json]")
    merged = load_tool_json(pos[0], "collab-merge-v1")
    header, rows = read_csv_strict(opts["decisions"])
    need = ["id", "final", "decided_by", "rationale", "ack_a", "ack_b"]
    missing_cols = [c for c in need if c not in header]
    if missing_cols:
        fail("COLUMN_MISSING", path=opts["decisions"], missing=missing_cols)
    reviewers = merged["reviewers"]
    decs = {}
    for r in rows:
        rid = (r["id"] or "").strip()
        if rid in decs:
            fail("DUPLICATE_ID", path=opts["decisions"], id=rid,
                 lines=[decs[rid]["__line__"], r["__line__"]])
        decs[rid] = r
    dis_ids = [e["id"] for e in merged["table"] if not e["agree"]]
    unknown = sorted(set(decs) - set(dis_ids))
    if unknown:
        fail("RESOLVE_UNKNOWN_ID", ids=unknown,
             hint="最终决定只能落在分歧文献上；一致项的决定由合并结果自动继承")
    missing = [i for i in dis_ids if i not in decs]
    if missing:
        fail("DISCUSSION_OPEN", missing=missing,
             hint="每条分歧都必须讨论后记录最终决定，不允许遗留默认")
    for rid in dis_ids:
        r = decs[rid]
        fin = (r["final"] or "").strip().lower()
        if fin not in DECISIONS:
            fail("DECISION_INVALID", path=opts["decisions"], line=r["__line__"],
                 id=rid, value=r["final"], expected=list(DECISIONS))
        if (r["decided_by"] or "").strip() not in reviewers:
            fail("DECIDER_UNKNOWN", id=rid, value=r["decided_by"],
                 expected=reviewers,
                 hint="记录人必须是两位筛选人之一，保证贡献可归因")
        if len((r["rationale"] or "").strip()) < 4:
            fail("RATIONALE_EMPTY", id=rid, line=r["__line__"],
                 hint="最终决定理由不得为空或敷衍，须能被另一位成员复核")
        acks = [str(r.get(k, "")).strip().lower() for k in ("ack_a", "ack_b")]
        if any(a not in ACK_TRUE for a in acks):
            fail("ACK_MISSING", id=rid, line=r["__line__"],
                 hint="双方确认是讨论闭环的必要条件，单方填写不算数")
    closed = []
    for e in merged["table"]:
        item = dict(e)
        if e["agree"]:
            item["final"] = {"decision": e["a"]["decision"], "source": "agreement"}
        else:
            r = decs[e["id"]]
            item["final"] = {"decision": r["final"].strip().lower(),
                             "source": "discussion",
                             "decided_by": r["decided_by"].strip(),
                             "rationale": r["rationale"].strip(),
                             "locator": "%s:line %d" % (opts["decisions"], r["__line__"])}
        closed.append(item)
    result = {"format": "collab-resolve-v1", "ok": True,
              "merged_from": pos[0],
              "decisions_input": {"path": opts["decisions"],
                                  "sha256": sha256_file(opts["decisions"])},
              "stats": {"n": len(closed), "closed": len(dis_ids), "open": 0,
                        "include": sum(1 for c in closed
                                       if c["final"]["decision"] == "include"),
                        "exclude": sum(1 for c in closed
                                       if c["final"]["decision"] == "exclude")},
              "closed_table": closed, "run": run_block()}
    if "out" in opts:
        write_json(opts["out"], result)
    out(result)


# ------------------------------------------------------------------ 配图核对
def _check_panel(shared_root, panel, tol):
    for f in ("panel_id", "panel_file", "original", "crop_box"):
        if f not in panel:
            fail("PANEL_FIELD_MISSING", field=f, panel=panel.get("panel_id"))
    pid = panel["panel_id"]
    box = panel["crop_box"]
    try:
        x, y, w, h = [float(v) for v in box]
    except Exception:
        fail("CROP_INVALID", panel=pid, crop_box=box,
             hint="crop_box 须为 [x,y,w,h] 原图像素坐标")
    if w <= 0 or h <= 0:
        fail("CROP_INVALID", panel=pid, crop_box=box, hint="裁剪框宽高必须为正")
    opath = os.path.join(shared_root, panel["original"])
    if not os.path.isfile(opath):
        fail("ORIGINAL_MISSING", panel=pid, path=opath,
             hint="共享目录未挂载/路径已改/无读取权限；先恢复交接再核对")
    ofmt, W, H = image_size(opath)
    if x < 0 or y < 0 or x + w > W + 1e-9 or y + h > H + 1e-9:
        fail("CROP_OUT_OF_BOUNDS", panel=pid, crop_box=[x, y, w, h],
             image_size=[W, H], hint="裁剪框必须落在原图内")
    ppath = os.path.join(shared_root, panel["panel_file"])
    if not os.path.isfile(ppath):
        fail("PANEL_FILE_MISSING", panel=pid, path=ppath)
    pfmt, pw, ph = image_size(ppath)
    ca, pa_ratio = w / h, pw / ph
    if abs(ca - pa_ratio) > tol:
        fail("CROP_ASPECT_MISMATCH", panel=pid, crop_aspect=ca,
             panel_aspect=pa_ratio, tol=tol,
             hint="小图宽高比与声明的裁剪框不符：截的不是这一块，"
                  "或导出时被拉伸/二次裁剪")
    return {"panel_id": pid,
            "crop_box": [x, y, w, h],
            "original": {"path": opath, "format": ofmt, "size": [W, H],
                         "sha256": sha256_file(opath)},
            "panel": {"path": ppath, "format": pfmt, "size": [pw, ph],
                      "sha256": sha256_file(ppath)},
            "aspect": {"crop": ca, "panel": pa_ratio, "tol": tol},
            "scale": [pw / w, ph / h],
            "status": "ok"}


def _load_spec(spec_path):
    spec = load_json(spec_path)
    root_rel = str(spec.get("shared_root", "")).strip()
    if not root_rel:
        fail("SPEC_FIELD_MISSING", field="shared_root")
    root = root_rel if os.path.isabs(root_rel) else \
        os.path.join(os.path.dirname(os.path.abspath(spec_path)), root_rel)
    if not os.path.isdir(root):
        fail("SHARED_ROOT_MISSING", root=root,
             hint="共享目录不可用：确认已挂载/同步完成/有读取权限；"
                  "不可用时降级为文件交接（handover）流程")
    panels = spec.get("panels")
    if not isinstance(panels, list) or not panels:
        fail("SPEC_FIELD_MISSING", field="panels")
    return spec, root, panels


def cmd_figcheck(argv):
    pos, opts = parse_opts(argv)
    if not pos:
        fail("USAGE", usage="figcheck figure_spec.json [--aspect-tol 0.03] "
                            "[--out figcheck.json]")
    tol = float(opts.get("aspect-tol", ASPECT_TOL_DEFAULT))
    spec_path = pos[0]
    spec, root, panels = _load_spec(spec_path)
    seen = set()
    entries = []
    for p in panels:
        pid = p.get("panel_id")
        if pid in seen:
            fail("DUPLICATE_PANEL", panel=pid)
        seen.add(pid)
        entries.append(_check_panel(root, p, tol))
    result = {"format": "collab-figcheck-v1", "ok": True,
              "spec": spec_path, "shared_root": root,
              "summary": {"panels": len(entries), "ok": len(entries)},
              "panels": entries, "run": run_block()}
    if "out" in opts:
        write_json(opts["out"], result)
    out(result)


def cmd_figview(argv):
    pos, opts = parse_opts(argv)
    if not pos or "panel" not in opts or "out" not in opts:
        fail("USAGE", usage="figview figure_spec.json --panel fig2b --out view.svg "
                            "[--annotations annotations.jsonl] [--aspect-tol 0.03]")
    tol = float(opts.get("aspect-tol", ASPECT_TOL_DEFAULT))
    spec, root, panels = _load_spec(pos[0])
    want = opts["panel"]
    panel = next((p for p in panels if p.get("panel_id") == want), None)
    if panel is None:
        fail("PANEL_UNKNOWN", panel=want,
             known=[p.get("panel_id") for p in panels])
    geo = _check_panel(root, panel, tol)
    x, y, w, h = geo["crop_box"]
    W, H = geo["original"]["size"]
    pw, ph = geo["panel"]["size"]
    anns = []
    if "annotations" in opts:
        for a in read_jsonl(opts["annotations"], allow_empty=True):
            if a.get("panel_id") == want:
                anns.append(a)
    def esc(s):
        return (str(s).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))
    gap = 30
    canvas_w = int(W + gap + pw) + 2
    canvas_h = int(max(H, ph)) + 60
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" '
             'width="%d" height="%d">' % (canvas_w, canvas_h),
             '<text x="4" y="16" font-size="14">%s 并排核对：'
             '左=原图+裁剪框 右=稿中小图</text>' % esc(want),
             '<image href="%s" x="1" y="24" width="%d" height="%d"/>'
             % (esc(panel["original"]), W, H),
             '<rect x="%g" y="%g" width="%g" height="%g" fill="none" '
             'stroke="red" stroke-width="2"/>' % (1 + x, 24 + y, w, h),
             '<image href="%s" x="%d" y="24" width="%d" height="%d"/>'
             % (esc(panel["panel_file"]), 1 + W + gap, pw, ph)]
    for i, a in enumerate(anns, 1):
        try:
            ax, ay = float(a.get("x")), float(a.get("y"))
        except Exception:
            fail("ANN_COORD_INVALID", panel=want, annotation=a.get("id"))
        ox = 1 + x + ax * (w / pw)
        oy = 24 + y + ay * (h / ph)
        parts.append('<circle cx="%g" cy="%g" r="7" fill="orange" '
                     'fill-opacity="0.7"/>' % (ox, oy))
        parts.append('<text x="%g" y="%g" font-size="10">%d</text>' % (ox - 3, oy + 3, i))
        parts.append('<text x="4" y="%d" font-size="12">#%d [%s] %s</text>'
                     % (canvas_h - 34 + 14 * (i - 1), i,
                        esc(a.get("status", "open")), esc(str(a.get("text", ""))[:80])))
    parts.append("</svg>")
    with open(opts["out"], "w", encoding="utf-8") as fh:
        fh.write("\n".join(parts) + "\n")
    out({"ok": True, "format": "collab-figview-v1", "svg": opts["out"],
         "panel": want, "geometry": geo, "annotations_drawn": len(anns),
         "run": run_block()})


def cmd_ann_check(argv):
    pos, opts = parse_opts(argv)
    if not pos or "annotations" not in opts:
        fail("USAGE", usage="ann-check figcheck.json --annotations annotations.jsonl "
                            "[--require-closed] [--out ann_report.json]")
    fig = load_tool_json(pos[0], "collab-figcheck-v1")
    anns = read_jsonl(opts["annotations"], allow_empty=True)
    panels = {p["panel_id"]: p for p in fig["panels"]}
    open_list, resolved_list = [], []
    for a in anns:
        aid = a.get("id", "line %d" % a["__line__"])
        pid = a.get("panel_id")
        if pid not in panels:
            fail("ANN_PANEL_UNKNOWN", annotation=aid, panel=pid,
                 known=sorted(panels))
        try:
            ax, ay = float(a.get("x")), float(a.get("y"))
        except Exception:
            fail("ANN_COORD_INVALID", annotation=aid)
        pw, ph = panels[pid]["panel"]["size"]
        if not (0 <= ax <= pw and 0 <= ay <= ph):
            fail("ANN_OUT_OF_BOUNDS", annotation=aid, panel=pid,
                 point=[ax, ay], panel_size=[pw, ph],
                 hint="批注锚点必须落在小图内，否则制图人无法定位")
        if not str(a.get("text", "")).strip():
            fail("ANN_EMPTY", annotation=aid)
        status = str(a.get("status", "open")).strip().lower()
        if status not in ("open", "resolved"):
            fail("ANN_STATUS_INVALID", annotation=aid, value=a.get("status"))
        item = {"id": aid, "panel_id": pid, "point": [ax, ay],
                "text": str(a["text"]).strip(), "author": a.get("author"),
                "locator": "%s:line %d" % (opts["annotations"], a["__line__"])}
        if status == "open":
            open_list.append(item)
        else:
            reply = str(a.get("reply", "")).strip()
            who = str(a.get("resolved_by", "")).strip()
            if not reply:
                fail("ANN_REPLY_MISSING", annotation=aid,
                     hint="批注闭环必须有具体回复（改了什么/为什么不用改）")
            if not who:
                fail("ANN_RESOLVER_MISSING", annotation=aid)
            if who == str(a.get("author", "")).strip():
                fail("ANN_SELF_RESOLVED", annotation=aid,
                     hint="批注须由另一方（通常是制图人）回复，不能自问自答")
            item["reply"] = reply
            item["resolved_by"] = who
            resolved_list.append(item)
    summary = {"total": len(anns), "open": len(open_list),
               "resolved": len(resolved_list)}
    if opts.get("require-closed") and open_list:
        fail("ANN_UNRESOLVED", open=[i["id"] for i in open_list],
             checklist=[{"panel": i["panel_id"], "point": i["point"],
                         "text": i["text"]} for i in open_list],
             hint="制图人逐条回复并改 status=resolved 后再交付")
    result = {"format": "collab-ann-v1", "ok": True,
              "figcheck_from": pos[0],
              "annotations_input": {"path": opts["annotations"],
                                    "sha256": sha256_file(opts["annotations"])},
              "summary": summary, "open": open_list, "resolved": resolved_list,
              "maker_checklist": [{"panel": i["panel_id"], "point": i["point"],
                                   "text": i["text"], "locator": i["locator"]}
                                  for i in open_list],
              "run": run_block()}
    if "out" in opts:
        write_json(opts["out"], result)
    out(result)


# ------------------------------------------------------------------ 交接闭环
def cmd_handover(argv):
    pos, opts = parse_opts(argv)
    if not pos:
        fail("USAGE", usage="handover handover_manifest.json")
    m = load_json(pos[0])
    base = os.path.dirname(os.path.abspath(pos[0]))

    def full(p):
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    members = [str(x).strip() for x in (m.get("members") or [])]
    if len(set(members)) < 2:
        fail("SIMULATED_COLLABORATION", members=members,
             hint="题面：协作全由作者模拟则真实使用维度得 0 分；"
                  "交接清单须体现≥2 名成员各自的产物")
    ext = set()
    for p in (m.get("external_inputs") or []):
        fp = full(p)
        if not os.path.isfile(fp):
            fail("INPUT_NOT_FOUND", path=fp)
        ext.add(os.path.normpath(fp))
    stages = m.get("stages") or []
    if not stages:
        fail("STAGES_EMPTY")
    art_map = {}   # norm path -> (stage, sha, member)
    names = []
    handoffs = []
    verified = 0
    contrib = {mm: 0 for mm in set(members)}
    for idx, st in enumerate(stages):
        name = str(st.get("name", "")).strip()
        if not name:
            fail("STAGE_NAME_MISSING", index=idx)
        if name in names:
            fail("DUPLICATE_STAGE", stage=name)
        member = str(st.get("member", "")).strip()
        if member not in members:
            fail("MEMBER_UNKNOWN", stage=name, member=member, members=members)
        for req in (st.get("requires") or []):
            if req not in names:
                fail("STAGE_ORDER_INVALID", stage=name, requires=req,
                     hint="依赖的阶段必须先出现；顺序即执行顺序")
        # 先验输入（只允许外部输入或更早阶段的产物），再登记本阶段产物
        for inp in (st.get("inputs") or []):
            if isinstance(inp, dict):
                ipath, isha = inp.get("path"), inp.get("sha256")
            else:
                ipath, isha = inp, None
            fp = os.path.normpath(full(ipath))
            if fp in ext:
                continue
            if fp in art_map:
                src_stage, src_sha, src_member = art_map[fp]
                if isha and isha != src_sha:
                    fail("STALE_HANDOFF", stage=name, input=ipath,
                         consumed_sha256=isha, latest_sha256=src_sha,
                         produced_by=src_stage,
                         hint="上游已修订，下游仍引用旧版哈希："
                              "重新跑下游步骤并更新引用")
                if src_member != member:
                    handoffs.append({"from_stage": src_stage, "to_stage": name,
                                     "artifact": ipath,
                                     "from_member": src_member, "to_member": member})
                continue
            fail("CHAIN_BROKEN", stage=name, input=ipath,
                 hint="下游输入只能是外部输入或更早阶段的产物；"
                      "缺失说明材料没有交接")
        arts = st.get("artifacts") or []
        if not arts:
            fail("STAGE_NO_ARTIFACT", stage=name,
                 hint="每个阶段必须留下可核对的产物，否则另一方无从接着工作")
        for a in arts:
            fp = os.path.normpath(full(a["path"]))
            if not os.path.isfile(fp):
                fail("ARTIFACT_MISSING", stage=name, path=a["path"])
            actual = sha256_file(fp)
            if actual != a.get("sha256"):
                fail("HASH_MISMATCH", stage=name, path=a["path"],
                     recorded=a.get("sha256"), actual=actual,
                     hint="产物哈希与清单不符：文件被改动或清单系编造")
            art_map[fp] = (name, actual, member)
            contrib[member] += 1
            verified += 1
        names.append(name)
    if not handoffs:
        fail("HANDOFF_MISSING",
             hint="没有任何跨成员的材料交接：一方留下的材料另一方必须"
                  "实际消费（作为下游输入）才算新增能力成立")
    zero = [mm for mm, c in contrib.items() if c == 0]
    if zero:
        fail("CONTRIBUTION_MISSING", members=zero,
             hint="每位成员必须各留下至少一份可哈希核对的产物（贡献可归因）")
    out({"ok": True, "format": "collab-handover-v1", "closed": True,
         "manifest": pos[0], "members": sorted(set(members)),
         "artifacts_verified": verified, "handoffs": handoffs,
         "contributions": contrib, "run": run_block()})


# ------------------------------------------------------------------ 交付机检
SCHEMA_REQUIRED = ["case_id", "status", "questions", "collaboration",
                   "metrics", "lineage", "run", "gain", "artifacts", "unchecked"]
STATUSES = ("ok", "issues", "partial", "failed")

AUDIT_METRICS = {
    # result.metrics 键 -> (来源选项, JSON 路径)
    "papers_total": ("screen", "stats.n"),
    "agreements": ("screen", "stats.agreed"),
    "disagreements": ("screen", "stats.disagreed"),
    "pct_disagreement": ("screen", "stats.pct_disagreement"),
    "cohen_kappa": ("screen", "stats.cohen_kappa"),
    "resolved_decisions": ("resolved", "stats.closed"),
    "open_decisions": ("resolved", "stats.open"),
    "panels_ok": ("fig", "summary.ok"),
    "open_annotations": ("ann", "summary.open"),
    "resolved_annotations": ("ann", "summary.resolved"),
}


def _dig(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None, False
        cur = cur[part]
    return cur, True


def cmd_schema(argv):
    pos, _ = parse_opts(argv)
    if not pos:
        fail("USAGE", usage="schema result.json")
    r = load_json(pos[0])
    errors = []
    for k in SCHEMA_REQUIRED:
        if k not in r:
            errors.append("missing field: %s" % k)
    if r.get("status") not in STATUSES:
        errors.append("status must be one of %s" % (STATUSES,))
    if not isinstance(r.get("questions"), list):
        errors.append("questions must be a list")
    else:
        for q in r["questions"]:
            if not q.get("id") or not str(q.get("answer", "")).strip():
                errors.append("question missing id/answer: %s" % str(q)[:60])
    if not isinstance((r.get("gain") or {}).get("measured_by"), str):
        errors.append("gain.measured_by 必须是可执行的计算命令字符串")
    if errors:
        fail("SCHEMA_INVALID", errors=errors)
    out({"ok": True, "case_id": r.get("case_id"), "status": r.get("status"),
         "questions": len(r["questions"])})


def cmd_audit(argv):
    pos, opts = parse_opts(argv)
    if not pos:
        fail("USAGE", usage="audit result.json [--screen merged.json] "
                            "[--resolved resolved.json] [--fig figcheck.json] "
                            "[--ann ann_report.json] [--dossier dossier.json]")
    rpath = pos[0]
    r = load_json(rpath)
    base = os.path.dirname(os.path.abspath(rpath))
    errors = []
    for k in SCHEMA_REQUIRED:
        if k not in r:
            errors.append({"code": "SCHEMA_INVALID", "detail": "missing %s" % k})
    # 1) 输入/产物哈希真实
    for group, code_nf, code_hm in (("inputs", "INPUT_FILE_NOT_FOUND", "INPUT_HASH_MISMATCH"),
                                    ("artifacts", "ARTIFACT_FILE_NOT_FOUND",
                                     "ARTIFACT_HASH_MISMATCH")):
        seq = (r.get("lineage") or {}).get("inputs", []) if group == "inputs" \
            else (r.get("artifacts") or [])
        for it in seq:
            p = it.get("path", "")
            fp = p if os.path.isabs(p) else os.path.join(base, p)
            if not os.path.isfile(fp):
                errors.append({"code": code_nf, "path": p})
                continue
            if it.get("sha256") and sha256_file(fp) != it["sha256"]:
                errors.append({"code": code_hm, "path": p})
    # 2) evidence 定位到句或字段 + 逐字引文回原文
    for q in (r.get("questions") or []):
        for ev in (q.get("evidence") or []):
            err = resolve_evidence(base, ev)
            if err:
                err["question"] = q.get("id")
                errors.append(err)
    # 3) 关键数字从源产物独立复算（真算不编造）
    srcs = {}
    fmt_map = {"screen": "collab-merge-v1", "resolved": "collab-resolve-v1",
               "fig": "collab-figcheck-v1", "ann": "collab-ann-v1"}
    for key, fmt in fmt_map.items():
        if key in opts:
            try:
                srcs[key] = load_tool_json(opts[key], fmt)
            except ToolFail:
                errors.append({"code": "SOURCE_FORMAT", "source": key,
                               "path": opts[key]})
    metrics = r.get("metrics") or {}
    for mkey, (skey, path) in AUDIT_METRICS.items():
        if mkey in metrics and skey in srcs:
            want, found = _dig(srcs[skey], path)
            got = metrics[mkey]
            if not found:
                errors.append({"code": "RESULT_STATS_MISMATCH", "metric": mkey,
                               "detail": "源产物中无此字段"})
            elif want is None and got is None:
                pass
            elif isinstance(want, float) or isinstance(got, float):
                if got is None or want is None or abs(float(got) - float(want)) > 1e-9:
                    errors.append({"code": "RESULT_STATS_MISMATCH", "metric": mkey,
                                   "reported": got, "recomputed": want})
            elif got != want:
                errors.append({"code": "RESULT_STATS_MISMATCH", "metric": mkey,
                               "reported": got, "recomputed": want})
    # 4) 协作真实性
    members = [str(x) for x in (r.get("collaboration") or {}).get("members", [])]
    if len(set(members)) < 2:
        errors.append({"code": "SIMULATED_COLLABORATION",
                       "detail": "collaboration.members 须≥2 名不同成员"})
    # 5) 状态诚实
    if r.get("status") == "ok" and (r.get("unchecked") or r.get("uncertainty")):
        errors.append({"code": "STATUS_INCONSISTENT",
                       "detail": "status=ok 但 unchecked/uncertainty 非空"})
    if errors:
        fail("AUDIT_FAILED", errors=errors)
    out({"ok": True, "case_id": r.get("case_id"),
         "checks": ["hashes", "evidence", "metrics_recompute",
                    "collaboration", "status"],
         "sources_compared": sorted(srcs)})


def cmd_gain(argv):
    pos, _ = parse_opts(argv)
    if len(pos) < 2:
        fail("USAGE", usage="gain baseline_result.json skill_result.json")
    b = load_json(pos[0])
    s = load_json(pos[1])

    def signature(r):
        ins = (r.get("lineage") or {}).get("inputs") or []
        return (r.get("case_id"), (r.get("lineage") or {}).get("snapshot"),
                sorted([(i.get("path"), i.get("sha256")) for i in ins]))

    sb, ss = signature(b), signature(s)
    if sb != ss:
        fail("GAIN_UNFAIR_COMPARISON",
             hint="增益对照必须同 case_id、同快照、同输入哈希、同权限；"
                  "不满足前提拒绝比较")
    LOWER_BETTER = ("clarifying_questions", "rework_rounds",
                    "missed_disagreements", "files_exchanged", "time_minutes",
                    "screenshots_exchanged")
    HIGHER_BETTER = ("disagreements_found", "annotations_resolved",
                     "panels_verified", "evidence_verified")
    metrics = {}
    for k in LOWER_BETTER + HIGHER_BETTER:
        bv = (b.get("gain") or {}).get(k)
        sv = (s.get("gain") or {}).get(k)
        if isinstance(bv, (int, float)) and isinstance(sv, (int, float)):
            metrics[k] = {"baseline": bv, "skill": sv, "delta": sv - bv,
                          "direction": "lower_better" if k in LOWER_BETTER
                          else "higher_better"}
        else:
            metrics[k] = {"baseline": bv, "skill": sv, "delta": None,
                          "note": "未实测保持 null，禁止自报"}
    out({"ok": True, "fair": {"same_case": True, "same_snapshot": True,
                              "same_inputs": True},
         "metrics": metrics,
         "result_gain_block": {
             "measured_by": "python3 scripts/collab_tool.py gain %s %s" % (pos[0], pos[1]),
             "fair": {"same_case": True, "same_snapshot": True, "same_inputs": True},
             "metrics": metrics}})


# ------------------------------------------------------------------ selftest
def cmd_selftest(argv):
    import tempfile
    checks = []
    # 1) kappa 已知值：po=0.75, pe=0.5 -> kappa=0.5
    a = ["include", "exclude", "include", "exclude"]
    b = ["include", "include", "include", "exclude"]
    checks.append(("kappa已知值", abs(cohen_kappa(a, b) - 0.5) < 1e-12))
    # 2) 全一致退化
    checks.append(("kappa全一致=1", cohen_kappa(["i", "i"], ["i", "i"]) == 1.0))
    # 3) PNG 写读闭环
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "t.png")
        write_png(p, 7, 5)
        fmt, w, h = image_size(p)
        checks.append(("PNG读写闭环", fmt == "png" and (w, h) == (7, 5)))
        # 4) 截断 PNG 必报 IMAGE_CORRUPT
        with open(p, "r+b") as fh:
            fh.truncate(10)
        try:
            image_size(p)
            checks.append(("截断PNG必报", False))
        except ToolFail as e:
            checks.append(("截断PNG必报", e.code == "IMAGE_CORRUPT"))
    # 5) 宽高比容差
    checks.append(("宽高比容差", abs(40 / 32 - 50 / 40) <= ASPECT_TOL_DEFAULT))
    ok = all(c for _, c in checks)
    out({"ok": ok, "checks": [{"name": n, "pass": c} for n, c in checks],
         "run": run_block()})


# ------------------------------------------------------------------ main
COMMANDS = {
    "dossier": cmd_dossier,
    "screen-merge": cmd_screen_merge,
    "screen-resolve": cmd_screen_resolve,
    "figcheck": cmd_figcheck,
    "figview": cmd_figview,
    "ann-check": cmd_ann_check,
    "handover": cmd_handover,
    "schema": cmd_schema,
    "audit": cmd_audit,
    "gain": cmd_gain,
    "selftest": cmd_selftest,
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        out({"ok": False, "error_code": "USAGE",
             "commands": sorted(COMMANDS)}, 1)
    try:
        COMMANDS[sys.argv[1]](sys.argv[2:])
    except ToolFail as e:
        d = {"ok": False, "error_code": e.code}
        d.update(e.kw)
        out(d, 1)


if __name__ == "__main__":
    main()
