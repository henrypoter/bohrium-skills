#!/usr/bin/env python3
"""edit_tool：科研绘图·局部修改与连续版本保护 机检工具（纯标准库）。

五道闸，全部 0=通过 1=校验失败 2=用法错误，JSON 输出到 stdout：
  plan   修改计划回原文逐字核对：目标/修改/保护引文必须逐字出自 case.json，
         底图版本与案例指定一致，编辑类型限定 color/material/shape/replace，
         替换素材必须真实存在，区域不得越界。
  chain  连续版本链：每轮底图=案例指定版本的真实文件（SHA-256 核验），
         且此前已确认轮次的修改在后续版本指定区域内像素级保留（重叠区按
         后改优先豁免），丢失即 CONFIRMED_EDIT_LOST。
  diff   单轮像素机检：保护区（编辑框外）零漂移，编辑框内确有变化，
         颜色类修改的目标色均值达标；尺寸漂移直接失败。
  audit  交付审计：result.json 字段/状态、逐轮产物存在且哈希真实、
         引文回原文、diff 真算通过、修改记录逐轮成节、gain 有计算命令。
  gain   使用增益对照：同 case_id + 同输入哈希集才比较，否则拒绝。
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pnglite  # noqa: E402

ALLOWED_EDIT_TYPES = ("color", "material", "shape", "replace")
OUT_OF_SCOPE_HINTS = ("text", "typography", "layout", "文字", "排版", "语言版本")
REQUIRED_RESULT_FIELDS = ("case_id", "status", "rounds", "edit_log", "artifacts",
                          "gain", "unchecked", "sources", "change_log")
REQUIRED_ROUND_FIELDS = ("round", "base_version", "output", "sha256",
                         "directive_quote", "checks")
STATUSES = ("ok", "issues", "partial", "failed")


def emit(code, **payload):
    payload.setdefault("ok", code == 0)
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    sys.exit(code)


def fail(error_code, message, **extra):
    payload = {"error_code": error_code, "error": message}
    payload.update(extra)
    emit(1, **payload)


def load_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        emit(2, ok=False, error_code="INPUT_MISSING", error="file not found: %s" % path)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        emit(2, ok=False, error_code="INPUT_INVALID", error="%s: %s" % (path, exc))


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def round_strings(node):
    """递归收集 dict/list 中全部字符串，供逐字引文核对。"""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from round_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from round_strings(value)


def quote_verbatim(quote, raw_case_text, case_round):
    if not isinstance(quote, str) or not quote.strip():
        return False
    if quote in raw_case_text:
        return True
    return any(quote in s for s in round_strings(case_round))


def parse_color(text):
    if not isinstance(text, str) or not text.startswith("#") or len(text) != 7:
        return None
    try:
        return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))
    except ValueError:
        return None


def parse_region(region):
    if (not isinstance(region, list) or len(region) != 4
            or any(not isinstance(v, int) or isinstance(v, bool) for v in region)):
        return None
    x, y, w, h = region
    if x < 0 or y < 0 or w <= 0 or h <= 0:
        return None
    return region


def iter_region(x, y, w, h):
    for yy in range(y, y + h):
        for xx in range(x, x + w):
            yield xx, yy


# ---------------------------------------------------------------- diff
def cmd_diff(argv):
    if len(argv) < 2:
        emit(2, ok=False, error="usage: diff BASE.png RESULT.png --region x y w h "
             "[--expect-color #RRGGBB] [--color-tolerance N] [--protect-tolerance N]")
    base_path, result_path = argv[0], argv[1]
    opts = argv[2:]
    region = None
    expect_color = None
    color_tol = 32
    protect_tol = 0
    i = 0
    while i < len(opts):
        key = opts[i]
        if key == "--region":
            region = [int(v) for v in opts[i + 1:i + 5]]
            i += 5
        elif key == "--expect-color":
            expect_color = parse_color(opts[i + 1])
            if expect_color is None:
                emit(2, ok=False, error_code="INPUT_INVALID", error="bad --expect-color")
            i += 2
        elif key == "--color-tolerance":
            color_tol = int(opts[i + 1]); i += 2
        elif key == "--protect-tolerance":
            protect_tol = int(opts[i + 1]); i += 2
        else:
            emit(2, ok=False, error="unknown option: %s" % key)
    region = parse_region(region)
    if region is None:
        emit(2, ok=False, error_code="INPUT_INVALID", error="--region x y w h required (ints, w/h>0)")
    for path in (base_path, result_path):
        if not os.path.isfile(path):
            emit(2, ok=False, error_code="INPUT_MISSING", error="file not found: %s" % path)
    try:
        bw, bh, base = pnglite.read_png(base_path)
        rw, rh, result = pnglite.read_png(result_path)
    except pnglite.PNGError as exc:
        fail("IMAGE_UNREADABLE", str(exc))
    if (bw, bh) != (rw, rh):
        fail("SIZE_MISMATCH", "base %dx%d vs result %dx%d" % (bw, bh, rw, rh),
             base_size=[bw, bh], result_size=[rw, rh])
    x, y, w, h = region
    if x + w > bw or y + h > bh:
        fail("REGION_OUT_OF_BOUNDS", "region %s exceeds %dx%d" % (region, bw, bh))
    changed_in, leaks = 0, []
    for yy in range(bh):
        for xx in range(bw):
            bi = (yy * bw + xx) * 3
            delta = max(abs(base[bi + c] - result[bi + c]) for c in range(3))
            inside = x <= xx < x + w and y <= yy < y + h
            if inside:
                if delta > 0:
                    changed_in += 1
            elif delta > protect_tol:
                if len(leaks) < 8:
                    leaks.append({"x": xx, "y": yy, "max_channel_delta": delta})
    if leaks:
        fail("PROTECTED_REGION_CHANGED",
             "保护区（编辑框外）出现像素漂移，禁止交付",
             changed_outside_region=len(leaks), leak_samples=leaks)
    area = w * h
    if changed_in == 0:
        fail("EDIT_NOT_APPLIED", "编辑框内 0 像素变化，修改未落实", region_area=area)
    rs = gs = bs = 0
    for xx, yy in iter_region(x, y, w, h):
        r, g, b = pnglite.pixel(result, bw, xx, yy)
        rs += r; gs += g; bs += b
    mean = (rs // area, gs // area, bs // area)
    mean_hex = "#%02X%02X%02X" % mean
    payload = {"size": [bw, bh], "region": region, "region_area": area,
               "changed_in_region": changed_in,
               "change_ratio": round(changed_in / area, 4),
               "changed_outside_region": 0, "mean_color_region": mean_hex}
    if expect_color is not None:
        dist = max(abs(mean[c] - expect_color[c]) for c in range(3))
        payload["expect_color"] = "#%02X%02X%02X" % expect_color
        payload["color_distance"] = dist
        if dist > color_tol:
            fail("COLOR_TARGET_MISS",
                 "编辑区均值 %s 距目标 %s 通道差 %d > 容差 %d"
                 % (mean_hex, payload["expect_color"], dist, color_tol), **payload)
    emit(0, **payload)


# ---------------------------------------------------------------- plan
def cmd_plan(argv):
    if len(argv) < 2:
        emit(2, ok=False, error="usage: plan CASE.json PLAN.json [--image-dir DIR] [--asset-root DIR]")
    case_path, plan_path = argv[0], argv[1]
    image_dir = asset_root = None
    i = 2
    while i < len(argv):
        if argv[i] == "--image-dir":
            image_dir = argv[i + 1]; i += 2
        elif argv[i] == "--asset-root":
            asset_root = argv[i + 1]; i += 2
        else:
            emit(2, ok=False, error="unknown option: %s" % argv[i])
    case = load_json(case_path)
    plan = load_json(plan_path)
    with open(case_path, encoding="utf-8") as fh:
        raw_case_text = fh.read()
    if plan.get("case_id") != case.get("case_id"):
        fail("CASE_ID_MISMATCH", "plan.case_id != case.case_id",
             plan_case_id=plan.get("case_id"), case_id=case.get("case_id"))
    case_rounds = case.get("rounds") or []
    plan_rounds = plan.get("rounds") or []
    if [r.get("round") for r in plan_rounds] != [r.get("round") for r in case_rounds]:
        fail("ROUND_MISMATCH", "计划轮次与案例轮次不一致",
             case_rounds=[r.get("round") for r in case_rounds],
             plan_rounds=[r.get("round") for r in plan_rounds])
    base_image = None
    if image_dir:
        images = {im.get("version"): im.get("path") for im in case.get("images", [])}
        v0 = images.get("v0")
        if v0:
            base_image = os.path.join(image_dir, v0)
    summaries = []
    for cround, pround in zip(case_rounds, plan_rounds):
        tag = "round %s" % cround.get("round")
        if pround.get("base_version") != cround.get("base_version"):
            fail("WRONG_BASE_VERSION",
                 "%s 计划底图 %s，案例指定 %s（选错底图会丢失已确认修改）"
                 % (tag, pround.get("base_version"), cround.get("base_version")),
                 round=cround.get("round"))
        edit_type = pround.get("edit_type")
        if edit_type not in ALLOWED_EDIT_TYPES:
            hint = "；疑似 G04 文字/排版任务，本题不处理" if any(
                h in str(edit_type) for h in OUT_OF_SCOPE_HINTS) else ""
            fail("EDIT_TYPE_OUT_OF_SCOPE",
                 "%s edit_type=%r 不在 %s%s" % (tag, edit_type, ALLOWED_EDIT_TYPES, hint),
                 round=cround.get("round"))
        for field in ("directive_quote", "target_quote", "protection_quote"):
            quote = pround.get(field)
            if field == "directive_quote" and not quote:
                fail("QUOTE_MISSING", "%s 缺 directive_quote" % tag, round=cround.get("round"))
            if quote and not quote_verbatim(quote, raw_case_text, cround):
                fail("QUOTE_NOT_VERBATIM",
                     "%s %s 未逐字出自 case.json，禁止转述/编造修改指令：%r"
                     % (tag, field, quote), round=cround.get("round"))
        region = parse_region(pround.get("region"))
        if region is None:
            fail("REGION_INVALID", "%s region 须为 [x,y,w,h] 正整数" % tag,
                 round=cround.get("round"))
        if base_image and os.path.isfile(base_image):
            bw, bh, _ = pnglite.read_png(base_image)
            if region[0] + region[2] > bw or region[1] + region[3] > bh:
                fail("REGION_OUT_OF_BOUNDS", "%s region %s 超出底图 %dx%d"
                     % (tag, region, bw, bh), round=cround.get("round"))
        if cround.get("expect_color") and pround.get("expect_color") != cround.get("expect_color"):
            fail("EXPECT_COLOR_MISMATCH", "%s 目标色与案例不一致" % tag,
                 round=cround.get("round"))
        if edit_type == "replace":
            asset = pround.get("replacement_asset")
            root = asset_root or "."
            if not asset or not os.path.isfile(os.path.join(root, asset)):
                fail("MATERIAL_FILE_MISSING",
                     "%s 素材替换缺少真实替换素材文件：%r（不得凭空捏造素材）"
                     % (tag, asset), round=cround.get("round"))
        summaries.append({"round": cround.get("round"), "edit_type": edit_type,
                          "base_version": pround.get("base_version"), "region": region})
    emit(0, case_id=case.get("case_id"), rounds=len(plan_rounds), round_summaries=summaries)


# ---------------------------------------------------------------- chain
def _version_index(version):
    try:
        return int(str(version).lstrip("vV"))
    except ValueError:
        return None


def cmd_chain(argv):
    if len(argv) < 3 or argv[2] != "--image-dir":
        emit(2, ok=False, error="usage: chain CASE.json PLAN.json --image-dir DIR")
    case, plan = load_json(argv[0]), load_json(argv[1])
    image_dir = argv[3]
    images = {im.get("version"): im.get("path") for im in case.get("images", [])}
    version_path = {"v0": os.path.join(image_dir, images["v0"])} if "v0" in images else {}
    rounds = sorted(plan.get("rounds") or [], key=lambda r: r.get("round", 0))
    case_by_round = {r.get("round"): r for r in case.get("rounds") or []}
    for pr in rounds:
        version_path["v%d" % _version_index(pr.get("round"))] = os.path.join(
            image_dir, pr.get("output", ""))
    decoded = {}
    for version, path in sorted(version_path.items()):
        if not os.path.isfile(path):
            fail("VERSION_FILE_MISSING", "版本文件不存在：%s (%s)" % (version, path),
                 version=version)
        try:
            decoded[version] = pnglite.read_png(path)
        except pnglite.PNGError as exc:
            fail("IMAGE_UNREADABLE", "%s: %s" % (path, exc), version=version)
    sizes = {(d[0], d[1]) for d in decoded.values()}
    if len(sizes) != 1:
        fail("SIZE_MISMATCH", "版本间尺寸不一致：%s" % sorted(sizes))
    checks = 0
    for pr in rounds:
        rnd = pr.get("round")
        cround = case_by_round.get(rnd, {})
        if pr.get("base_version") != cround.get("base_version"):
            fail("WRONG_BASE_VERSION",
                 "round %s 底图 %s，案例指定 %s" % (rnd, pr.get("base_version"),
                 cround.get("base_version")), round=rnd)
        for field, version in (("base_sha256", pr.get("base_version")),
                               ("output_sha256", "v%d" % _version_index(rnd))):
            recorded = pr.get(field)
            if recorded:
                actual = sha256_file(version_path[version])
                if recorded != actual:
                    fail("HASH_MISMATCH", "round %s %s 记录哈希与实际不符" % (rnd, field),
                         round=rnd, recorded=recorded, actual=actual)
    # 已确认修改继承：对每轮输出 v_i，凡已确认轮 j<i 的编辑区扣除
    # (j,i] 各轮（含本轮）编辑区后的剩余像素，必须与 v_j 输出逐像素一致。
    width, height = decoded["v0"][0], decoded["v0"][1]
    confirmed = [pr for pr in rounds if pr.get("confirmed", True)]
    for pr in confirmed:
        i = _version_index(pr.get("round"))
        vi = decoded["v%d" % i][2]
        for q in confirmed:
            j = _version_index(q.get("round"))
            if j >= i:
                continue
            region = parse_region(q.get("region"))
            later = [parse_region(r.get("region")) for r in confirmed
                     if j < _version_index(r.get("round")) <= i]
            later = [b for b in later if b]
            vj = decoded["v%d" % j][2]
            lost = []
            for xx, yy in iter_region(*region):
                if any(b[0] <= xx < b[0] + b[2] and b[1] <= yy < b[1] + b[3] for b in later):
                    continue  # 后续轮次有意再编辑的重叠区，后改优先
                if pnglite.pixel(vi, width, xx, yy) != pnglite.pixel(vj, width, xx, yy):
                    lost.append({"x": xx, "y": yy})
                    if len(lost) >= 8:
                        break
            if lost:
                fail("CONFIRMED_EDIT_LOST",
                     "round %d 的输出丢失了 round %d 已确认修改（区域 %s 内像素回退/被改）"
                     % (i, j, region), lost_round=j, in_version="v%d" % i,
                     lost_samples=lost)
            checks += 1
    emit(0, versions=sorted(version_path), rounds=len(rounds),
         inheritance_checks=checks, size=[width, height])


# ---------------------------------------------------------------- audit
def cmd_audit(argv):
    if len(argv) < 6:
        emit(2, ok=False, error="usage: audit RESULT.json --case CASE.json "
             "--plan PLAN.json --dir OUTDIR")
    result = load_json(argv[0])
    opts = argv[1:]
    case = plan = outdir = raw_case_text = None
    i = 0
    while i < len(opts):
        if opts[i] == "--case":
            case = load_json(opts[i + 1])
            with open(opts[i + 1], encoding="utf-8") as fh:
                raw_case_text = fh.read()
            i += 2
        elif opts[i] == "--plan":
            plan = load_json(opts[i + 1]); i += 2
        elif opts[i] == "--dir":
            outdir = opts[i + 1]; i += 2
        else:
            emit(2, ok=False, error="unknown option: %s" % opts[i])
    errors = []

    def err(code, message, **extra):
        item = {"code": code, "message": message}
        item.update(extra)
        errors.append(item)

    for field in REQUIRED_RESULT_FIELDS:
        if field not in result:
            err("FIELD_MISSING", "result.json 缺字段 %s" % field, field=field)
    if errors:
        emit(1, ok=False, errors=errors)
    if case and result.get("case_id") != case.get("case_id"):
        err("CASE_ID_MISMATCH", "result.case_id 与案例不符")
    if result.get("status") not in STATUSES:
        err("STATUS_INVALID", "status 须为 %s 之一" % (STATUSES,))
    if case:
        case_by_round = {r.get("round"): r for r in case.get("rounds") or []}
    plan_by_round = {r.get("round"): r for r in (plan or {}).get("rounds") or []}
    for rr in result.get("rounds") or []:
        rnd = rr.get("round")
        for field in REQUIRED_ROUND_FIELDS:
            if field not in rr:
                err("ROUND_FIELD_MISSING", "round %s 缺 %s" % (rnd, field), round=rnd)
        quote = rr.get("directive_quote", "")
        cround = case_by_round.get(rnd, {}) if case else {}
        if case and not quote_verbatim(quote, raw_case_text, cround):
            err("QUOTE_NOT_VERBATIM", "round %s directive_quote 未逐字出自案例" % rnd, round=rnd)
        output = rr.get("output", "")
        opath = os.path.join(outdir, output) if outdir else output
        if not os.path.isfile(opath):
            err("ARTIFACT_MISSING", "round %s 产物不存在：%s" % (rnd, output), round=rnd)
        elif rr.get("sha256") and sha256_file(opath) != rr.get("sha256"):
            err("ARTIFACT_HASH_MISMATCH", "round %s 产物哈希造假/过期" % rnd, round=rnd)
        diff = (rr.get("checks") or {}).get("diff") or {}
        if diff.get("ok") is not True:
            err("DIFF_NOT_PASSED", "round %s 未附通过的 diff 真算结果" % rnd, round=rnd)
        if rr.get("checks") and rr.get("checks", {}).get("inherited") is not True:
            err("INHERITANCE_NOT_CONFIRMED", "round %s 未确认继承此前修改" % rnd, round=rnd)
        if plan and rnd in plan_by_round and rr.get("base_version") != plan_by_round[rnd].get("base_version"):
            err("WRONG_BASE_VERSION", "round %s 交付底图与计划不符" % rnd, round=rnd)
    log_path = result.get("edit_log", "")
    full_log = os.path.join(outdir, log_path) if outdir else log_path
    if not os.path.isfile(full_log):
        err("EDIT_LOG_MISSING", "修改记录不存在：%s" % log_path)
    else:
        with open(full_log, encoding="utf-8") as fh:
            log_text = fh.read()
        for rr in result.get("rounds") or []:
            if "round-%s" % rr.get("round") not in log_text:
                err("LOG_SECTION_MISSING", "修改记录缺 round-%s 小节" % rr.get("round"),
                    round=rr.get("round"))
    for art in result.get("artifacts") or []:
        apath = os.path.join(outdir, art.get("path", "")) if outdir else art.get("path", "")
        if not os.path.isfile(apath):
            err("ARTIFACT_MISSING", "artifacts 指向不存在文件：%s" % art.get("path"))
        elif art.get("sha256") and sha256_file(apath) != art.get("sha256"):
            err("ARTIFACT_HASH_MISMATCH", "artifacts 哈希不实：%s" % art.get("path"))
    gain = result.get("gain") or {}
    if not gain.get("measured_by"):
        err("GAIN_NOT_MEASURED", "gain 缺 measured_by 计算命令（无对照时指标留 null 也要给命令）")
    if errors:
        emit(1, ok=False, errors=errors)
    emit(0, case_id=result.get("case_id"), rounds=len(result.get("rounds") or []),
         artifacts=len(result.get("artifacts") or []))


# ---------------------------------------------------------------- gain
def _metrics(result):
    rounds = result.get("rounds") or []
    passed = sum(1 for r in rounds if (r.get("checks") or {}).get("diff", {}).get("ok") is True)
    violations = sum(int((r.get("checks") or {}).get("diff", {}).get("changed_outside_region") or 0)
                     for r in rounds)
    inherited = sum(1 for r in rounds if (r.get("checks") or {}).get("inherited") is True)
    return {"rounds_total": len(rounds), "rounds_diff_passed": passed,
            "rounds_inherited": inherited, "protected_violation_pixels": violations,
            "unchecked_count": len(result.get("unchecked") or [])}


def cmd_gain(argv):
    if len(argv) != 2:
        emit(2, ok=False, error="usage: gain BASELINE_RESULT.json SKILL_RESULT.json")
    baseline, skill = load_json(argv[0]), load_json(argv[1])
    if baseline.get("case_id") != skill.get("case_id"):
        fail("GAIN_UNFAIR_COMPARISON", "case_id 不同，拒绝比较")
    b_inputs = sorted(i.get("sha256", "") for i in (baseline.get("lineage") or {}).get("inputs", []))
    s_inputs = sorted(i.get("sha256", "") for i in (skill.get("lineage") or {}).get("inputs", []))
    if not b_inputs or b_inputs != s_inputs:
        fail("GAIN_UNFAIR_COMPARISON", "输入 SHA-256 集不同（非同输入同权限），拒绝比较",
             baseline_inputs=b_inputs, skill_inputs=s_inputs)
    bm, sm = _metrics(baseline), _metrics(skill)
    deltas = {k: sm[k] - bm[k] for k in bm}
    emit(0, case_id=skill.get("case_id"),
         fair={"same_case_id": True, "same_input_hashes": True},
         metrics={"baseline": bm, "skill": sm, "delta": deltas},
         result_gain_block={
             "rounds_diff_passed": sm["rounds_diff_passed"],
             "protected_violation_pixels": sm["protected_violation_pixels"],
             "baseline_rounds_diff_passed": bm["rounds_diff_passed"],
             "baseline_protected_violation_pixels": bm["protected_violation_pixels"],
             "measured_by": "python3 scripts/edit_tool.py gain baseline_result.json result.json"})


def main():
    if len(sys.argv) < 2:
        emit(2, ok=False, error="usage: edit_tool.py {plan|chain|diff|audit|gain} ...")
    cmd, rest = sys.argv[1], sys.argv[2:]
    {"diff": cmd_diff, "plan": cmd_plan, "chain": cmd_chain,
     "audit": cmd_audit, "gain": cmd_gain}.get(
        cmd, lambda _a: emit(2, ok=False, error="unknown command: %s" % cmd))(rest)


if __name__ == "__main__":
    main()
