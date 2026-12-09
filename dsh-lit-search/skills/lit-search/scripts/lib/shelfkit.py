#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shelfkit.py — lit-search S4 馆藏管理内核（纯 Python 3 标准库）。

四个命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：

  archive   入库清单核验：root 内 realpath 防逃逸、逐条存在性与完整 sha256 实算比对、
            命名正则、version_of/supersedes 版本链（断链/成环）、规模统计入 metrics。
  classify  整理计划核验：每个 action 必有 basis、tag_synonyms 别名归并、
            rename 缺字段命名回退、plan_sha256 幂等指纹、delete 必须带 protect（硬拦截）。
  qa        问答证据核验：claims 非空、引用文件在语料内（防逃逸）、quote 空白归一回查、
            locator 格式（L行/P页/段落号）、confidence 必填、不确定性分级声明。
  notes     批注核验：type 枚举、source.file 语料内存在（逃逸必拦 PATH_ESCAPE）、
            links 依据非空且落点存在、按来源文件统计、同名多哈希重复文献提示。

复用来源（competition-p5 已验证提交，仅取逻辑，接口按信封内核重写）：
  - dec-library-q1 file_tool.py：root 内 realpath/commonpath 防逃逸、分块 sha256、
    supersedes 断链与自环核验、size 复核。
  - dec-library-q2 file_tool.py：标签同义组归并、命名模板缺字段降级（不编造）、
    organize 幂等（计划指纹比对）与「不静默删除」闸门。
  - dec-library-q3 qa_tool.py：quote 逐字回查、locator 坐标核验、缺证必须显式交代。
  - dec-library-q4 annotation_tool.py：批注类型枚举、link basis 非空、
    关联端点必须落在批注集合内、NFKC/空白归一。

铁律：仅标准库（json/re/os/hashlib）；绝不裸异常；每条命中带 entry path/批注 id；
root/corpus 内文件访问一律 realpath 校验，逃逸必拦 PATH_ESCAPE。
"""
import hashlib
import json
import os
import re

from .envelope import (FigkitError, add_violation, mark_unchecked,  # noqa: F401
                       fail_command, read_json, bind_artifact, sha256_file)

MODULE_VERSION = "1.0.0"

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
CLASSIFY_OPS = {"move", "rename", "tag", "delete"}
NOTE_TYPES = {"highlight", "underline", "margin", "note"}
UNCERTAINTY_KINDS = {"insufficient", "conflicting", "unreadable", "permission"}
CONFIDENCE_WORDS = {"高", "中", "低", "high", "medium", "mid", "low"}
# 定位符：L行号 / P页码 / ¶或裸数字段落号（可带区间）。
LOCATOR_RE = re.compile(
    r"^(?:L\d+(?:-\d+)?|P\d+(?:-\d+)?|¶\s?\d+|(?:para(?:graph)?\.?\s?)\d+|¶?\d+)$",
    re.IGNORECASE)
# 命名模板未填充的占位痕迹（缺字段降级信号）。
PLACEHOLDER_RE = re.compile(r"<[^>\s]*>|\{\w+\}")
UNCERTAIN_WORDS_ZH = ("可能", "不确定", "证据不足", "存疑", "尚不明确", "无法确定")
UNCERTAIN_WORDS_EN = ("perhaps", "maybe", "uncertain", "unclear",
                      "insufficient evidence", "not conclusive")


# ================================================================ 公共小件

def _resolve_under(root_real, rel):
    """把相对路径解析为 root 内 realpath；越界/非法返回 None（复用 q1 _resolve_under 思路）。"""
    if not isinstance(rel, str) or not rel.strip():
        return None
    candidate = os.path.realpath(os.path.join(root_real, rel))
    if candidate != root_real and not candidate.startswith(root_real + os.sep):
        return None
    return candidate


def _require_root(ns, attr, usage):
    """取 root/corpus 目录：缺参 USAGE_ERROR，不存在 INPUT_NOT_FOUND，返回 realpath。"""
    value = getattr(ns, attr, None)
    if not value:
        paths = getattr(ns, "paths", None) or []
        value = paths[0] if paths else None
    if not value:
        fail_command("USAGE_ERROR", usage, {"missing": attr})
    if not os.path.isdir(value):
        fail_command("INPUT_NOT_FOUND", "--%s 目录不存在: %s" % (attr, value),
                     {"path": value})
    return os.path.realpath(value)


def _require_json(ns, attr, usage):
    value = getattr(ns, attr, None)
    if not value:
        fail_command("USAGE_ERROR", usage, {"missing": attr})
    return read_json(value)  # 缺文件/坏 JSON/坏编码 → FigkitError，error 信封 exit 2


def _norm_text(text):
    """空白归一（复用 q4 _norm 思路）：大小写折叠 + 去掉全部空白字符。"""
    return re.sub(r"\s+", "", str(text or "").casefold())


def _canonical_sha(obj):
    payload = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _write_out(env, ns):
    """--out/--outdir 指定时把 env 快照 JSON 落盘并 bind_artifact（自实现惯例）。"""
    out = getattr(ns, "out", None)
    outdir = getattr(ns, "outdir", None)
    if out and os.path.isdir(out):
        out = os.path.join(out, "%s-report.json" % env.get("command", "shelfkit"))
    if not out and outdir:
        out = os.path.join(outdir, "%s-report.json" % env.get("command", "shelfkit"))
    if not out:
        return
    snapshot = {key: env.get(key) for key in
                ("tool", "command", "version", "status", "summary", "metrics",
                 "violations", "unchecked", "next_actions")}
    snapshot["module_version"] = MODULE_VERSION
    try:
        parent = os.path.dirname(os.path.abspath(out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
    except OSError as exc:
        mark_unchecked(env, out, "报告写盘失败（%s）；信封仍以 stdout 为准" % exc)
        return
    bind_artifact(env, out)


def _finish(env, ns, summary, manual_steps):
    env["summary"] = summary
    for step in manual_steps:
        if step not in env["next_actions"]:
            env["next_actions"].append(step)
    if env["violations"]:
        env["next_actions"].append(
            "逐条处理 violations（每条已带定位），修复后重跑本命令直至 status=pass；"
            "无法机修的条目人工接管并在 result.json.limits 留痕。")
    _write_out(env, ns)


# ================================================================ archive

def cmd_archive(env, ns):
    """入库清单核验：存在性/哈希/命名/版本链 + 规模统计。"""
    usage = "archive 需要 --manifest <清单JSON> 与 --root <库根目录>"
    manifest = _require_json(ns, "manifest", usage)
    root_real = _require_root(ns, "root", usage)
    if not isinstance(manifest, dict):
        fail_command("INPUT_SCHEMA_INVALID",
                     "manifest 顶层必须是对象 {entries: [...], naming_pattern?}",
                     {"got": type(manifest).__name__})
    entries = manifest.get("entries")
    if not isinstance(entries, list):
        fail_command("INPUT_SCHEMA_INVALID", "manifest.entries 必须是数组")

    naming_re = None
    pattern = manifest.get("naming_pattern")
    if pattern:
        try:
            naming_re = re.compile(str(pattern))
        except re.error as exc:
            fail_command("USAGE_ERROR", "naming_pattern 不是合法正则: %s" % exc,
                         {"pattern": pattern})

    by_path = {}
    files_total, bytes_total = 0, 0
    for index, entry in enumerate(entries):
        label = "entries[%d]" % index
        if not isinstance(entry, dict):
            add_violation(env, "ENTRY_INVALID", target=label,
                          expected="对象 {path, sha256, ...}", actual=type(entry).__name__)
            continue
        rel = entry.get("path")
        if not isinstance(rel, str) or not rel.strip():
            add_violation(env, "ENTRY_INVALID", target=label,
                          expected="path 非空字符串", actual=repr(rel))
            continue
        if rel in by_path:
            add_violation(env, "ENTRY_DUPLICATE", target=rel,
                          expected="清单内 path 唯一", actual="重复出现")
            continue
        by_path[rel] = entry
        resolved = _resolve_under(root_real, rel)
        if resolved is None:  # 路径逃逸：硬拦截，绝不访问
            add_violation(env, "PATH_ESCAPE", target=rel,
                          expected="realpath 落在 root 内", actual="越出 root",
                          locator=label)
            continue
        if not os.path.isfile(resolved):
            add_violation(env, "FILE_MISSING", target=rel,
                          expected="root 内存在的文件", actual="不存在或非常规文件",
                          locator=label)
            continue
        files_total += 1
        try:
            actual_sha = sha256_file(resolved)
            actual_size = os.path.getsize(resolved)
        except OSError as exc:
            mark_unchecked(env, rel, "文件不可读（%s）；哈希未核，不计为通过" % exc)
            continue
        bytes_total += actual_size
        declared = str(entry.get("sha256", "") or "").lower()
        if declared != actual_sha:
            add_violation(env, "HASH_MISMATCH", target=rel,
                          expected=declared or "(未声明)", actual=actual_sha,
                          locator=label)
        if entry.get("size") not in (None, ""):
            try:
                if int(entry["size"]) != actual_size:
                    add_violation(env, "SIZE_MISMATCH", target=rel,
                                  expected=int(entry["size"]), actual=actual_size,
                                  locator=label)
            except (TypeError, ValueError):
                add_violation(env, "ENTRY_INVALID", target=rel,
                              expected="size 为整数", actual=repr(entry.get("size")),
                              locator=label)
        if naming_re is not None and not naming_re.search(os.path.basename(rel)):
            add_violation(env, "NAMING_VIOLATION", target=rel,
                          expected="文件名匹配 %s" % pattern,
                          actual=os.path.basename(rel), locator=label)

    # 版本链：supersedes 必须指向清单内已存在条目；同 version_of 组内成链无环。
    for rel, entry in by_path.items():
        sup = entry.get("supersedes")
        if sup in (None, ""):
            continue
        if sup == rel:
            add_violation(env, "VERSION_CYCLE", target=rel,
                          expected="supersedes 不得指向自身", actual=rel)
        elif sup not in by_path:
            add_violation(env, "VERSION_CHAIN_BROKEN", target=rel,
                          expected="supersedes 指向清单内已存在条目",
                          actual="%s（不在清单中）" % sup)
    groups = {}
    for rel, entry in by_path.items():
        base = entry.get("version_of")
        if base not in (None, ""):
            groups.setdefault(str(base), []).append(rel)
    for base, members in sorted(groups.items()):
        member_set = set(members)
        for rel in members:
            sup = by_path[rel].get("supersedes")
            if sup and sup in by_path and sup not in member_set:
                add_violation(env, "VERSION_CHAIN_BROKEN", target=rel,
                              expected="supersedes 目标在同一 version_of 组内",
                              actual="%s（组外条目）" % sup)
        color = {}

        def _visit(node, stack):
            state = color.get(node, 0)
            if state == 1:  # 灰点再遇 → 成环
                cycle = stack[stack.index(node):] + [node] if node in stack else [node]
                add_violation(env, "VERSION_CYCLE", target=base,
                              expected="同组 supersedes 成链无环",
                              actual=" -> ".join(cycle))
                return
            if state == 2:
                return
            color[node] = 1
            nxt = by_path[node].get("supersedes")
            if nxt in member_set:
                _visit(nxt, stack + [node])
            color[node] = 2

        for rel in members:
            _visit(rel, [])

    env["metrics"].update({
        "entries": len(entries),
        "files_total": files_total,
        "bytes_total": bytes_total,
        "version_groups": len(groups),
        "hash_checked": files_total,
    })
    _finish(env, ns,
            "archive: 核验 %d 条清单项（%d 个文件 / %d 字节 / %d 个版本组），%d 条违例"
            % (len(entries), files_total, bytes_total, len(groups),
               len(env["violations"])),
            ["人工确认 metrics.version_groups 中各版本组的 current 版本选择是否符合任务规则；"
             "机器只核验链完整，不裁决版本语义。"])


# ================================================================ classify

def cmd_classify(env, ns):
    """整理计划核验：依据/同义归并/命名回退/幂等/删除保护（硬拦截）。"""
    usage = "classify 需要 --plan <计划JSON> 与 --root <库根目录>"
    plan = _require_json(ns, "plan", usage)
    root_real = _require_root(ns, "root", usage)
    if not isinstance(plan, dict):
        fail_command("INPUT_SCHEMA_INVALID",
                     "plan 顶层必须是对象 {actions: [...]}", {"got": type(plan).__name__})
    actions = plan.get("actions")
    if not isinstance(actions, list):
        fail_command("INPUT_SCHEMA_INVALID", "plan.actions 必须是数组")
    naming_fallback = plan.get("naming_fallback")

    # 幂等：plan 声明 plan_sha256 时与 actions 的 canonical sha256 比对。
    declared_plan_sha = plan.get("plan_sha256")
    if declared_plan_sha:
        actual_plan_sha = _canonical_sha(actions)
        if str(declared_plan_sha).lower() != actual_plan_sha:
            add_violation(env, "NOT_IDEMPOTENT", target="plan",
                          expected=actual_plan_sha,
                          actual=str(declared_plan_sha).lower(),
                          locator="plan_sha256")
    else:
        mark_unchecked(env, "plan_sha256",
                       "计划未声明 plan_sha256，幂等性未校验；建议生成方写入后重跑")

    # 同义词表：canonical -> aliases；反向 alias -> canonical。
    synonyms = plan.get("tag_synonyms") or {}
    alias_to_canonical = {}
    for canonical, aliases in synonyms.items():
        for alias in aliases or []:
            alias_to_canonical[str(alias).casefold()] = str(canonical)
    tags_by_path = {}
    for index, action in enumerate(actions):
        if isinstance(action, dict) and isinstance(action.get("tags"), list):
            tags_by_path.setdefault(str(action.get("path", "")), []).extend(
                str(t) for t in action["tags"])

    op_counts = {}
    for index, action in enumerate(actions):
        label = "actions[%d]" % index
        if not isinstance(action, dict):
            add_violation(env, "ACTION_INVALID", target=label,
                          expected="对象 {op, path, basis, ...}",
                          actual=type(action).__name__)
            continue
        op = action.get("op")
        path = str(action.get("path", "") or "")
        target_name = path or label
        if op not in CLASSIFY_OPS:
            add_violation(env, "OP_INVALID", target=target_name,
                          expected=sorted(CLASSIFY_OPS), actual=repr(op),
                          locator=label)
            continue
        op_counts[op] = op_counts.get(op, 0) + 1
        # ① 依据必填
        if not str(action.get("basis", "") or "").strip():
            add_violation(env, "CLASSIFY_NO_BASIS", target=target_name,
                          expected="basis 说明分类/移动/删除依据", actual="空",
                          locator=label)
        # ⑤ delete 保护：硬拦截，无 protect 说明即违例
        if op == "delete" and not str(action.get("protect", "") or "").strip():
            add_violation(env, "DELETE_UNPROTECTED", target=target_name,
                          expected="protect 字段说明为何可删、是否已先归档",
                          actual="缺失", locator=label)
        # ⑥ 源文件存在性（root 内，realpath 防逃逸）
        resolved = _resolve_under(root_real, path)
        if resolved is None:
            add_violation(env, "PATH_ESCAPE", target=target_name,
                          expected="realpath 落在 root 内", actual="越出 root",
                          locator=label)
            continue
        if not os.path.isfile(resolved):
            add_violation(env, "FILE_MISSING", target=target_name,
                          expected="root 内存在的源文件", actual="不存在",
                          locator=label)
        # move/rename 目标路径：必填、root 内、rename 缺字段回退
        if op in ("move", "rename"):
            target = action.get("target")
            if not isinstance(target, str) or not target.strip():
                add_violation(env, "TARGET_MISSING", target=target_name,
                              expected="move/rename 必须给 target", actual=repr(target),
                              locator=label)
            else:
                if _resolve_under(root_real, target) is None:
                    add_violation(env, "PATH_ESCAPE", target=target,
                                  expected="target realpath 落在 root 内",
                                  actual="越出 root", locator=label)
                if op == "rename":
                    stem = os.path.splitext(os.path.basename(target))[0]
                    if (not stem or PLACEHOLDER_RE.search(os.path.basename(target))) \
                            and not naming_fallback:
                        add_violation(env, "NAMING_FALLBACK_MISSING",
                                      target=target_name,
                                      expected="目标文件名无缺字段占位，或 plan 声明 naming_fallback",
                                      actual=os.path.basename(target), locator=label)
        # ② 同文件 tags 内 canonical 与别名混用
        tags = [str(t) for t in action.get("tags") or []]
        folded = {t.casefold() for t in tags}
        for tag in tags:
            canonical = alias_to_canonical.get(tag.casefold())
            if canonical and canonical.casefold() in folded:
                add_violation(env, "TAG_SYNONYM_UNMERGED", target=target_name,
                              expected="标签统一归并为 canonical「%s」" % canonical,
                              actual="同文件混用「%s」与「%s」" % (canonical, tag),
                              locator=label)
    # ② 计划级混用：同一路径跨 action 一边用 canonical 一边用 alias（去重补报）
    for fpath, tags in sorted(tags_by_path.items()):
        folded = {t.casefold() for t in tags}
        aliases_used = sorted(t for t in folded if t in alias_to_canonical)
        canonicals_hit = sorted({alias_to_canonical[t] for t in aliases_used})
        for canonical in canonicals_hit:
            if canonical.casefold() in folded and not any(
                    v["code"] == "TAG_SYNONYM_UNMERGED" and v["target"] == fpath
                    for v in env["violations"]):
                add_violation(env, "TAG_SYNONYM_UNMERGED", target=fpath,
                              expected="全计划统一归并为 canonical「%s」" % canonical,
                              actual="跨 action 混用别名 %s" % aliases_used)

    env["metrics"].update({
        "actions": len(actions),
        "ops": op_counts,
        "deletes": op_counts.get("delete", 0),
        "synonym_groups": len(synonyms),
    })
    _finish(env, ns,
            "classify: 核验 %d 个动作（%s），%d 条违例"
            % (len(actions),
               ", ".join("%s=%d" % kv for kv in sorted(op_counts.items())) or "无",
               len(env["violations"])),
            ["DELETE_UNPROTECTED 为硬拦截：人工确认删除对象已归档或可再生，"
             "补 protect 说明后重跑；绝不静默删除。"])


# ================================================================ qa

def _check_qa_citation(env, corpus_real, citation, label):
    if not isinstance(citation, dict):
        add_violation(env, "CITATION_INVALID", target=label,
                      expected="对象 {file, locator, quote, confidence}",
                      actual=type(citation).__name__)
        return
    file_rel = citation.get("file")
    if not isinstance(file_rel, str) or not file_rel.strip():
        add_violation(env, "CITATION_FILE_MISSING", target=label,
                      expected="citation.file 非空相对路径", actual=repr(file_rel))
        return
    resolved = _resolve_under(corpus_real, file_rel)
    if resolved is None:  # 路径逃逸：硬拦截，绝不读取
        add_violation(env, "PATH_ESCAPE", target=file_rel,
                      expected="realpath 落在 corpus 内", actual="越出 corpus",
                      locator=label)
        return
    if not os.path.isfile(resolved):
        add_violation(env, "CITATION_FILE_MISSING", target=file_rel,
                      expected="corpus 内存在的文件", actual="不存在", locator=label)
    else:
        try:
            with open(resolved, "rb") as fh:
                text = fh.read().decode("utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            mark_unchecked(env, file_rel,
                           "文件无法以 UTF-8 读取（%s）；quote 未回查，"
                           "需 OCR/文本侧车后人工核对" % exc)
            text = None
        if text is not None:
            quote = citation.get("quote")
            if not isinstance(quote, str) or not quote.strip() \
                    or _norm_text(quote) not in _norm_text(text):
                add_violation(env, "CITATION_NOT_FOUND", target=file_rel,
                              expected="quote 为原文（空白归一后）子串",
                              actual=(str(quote)[:60] + "…") if quote and len(str(quote)) > 60
                                     else repr(quote),
                              locator=label)
    locator = citation.get("locator")
    locator_ok = False
    if isinstance(locator, dict):
        locator_ok = any(isinstance(locator.get(k), int)
                         and not isinstance(locator.get(k), bool) and locator.get(k) > 0
                         for k in ("line", "page", "paragraph"))
    elif isinstance(locator, str):
        locator_ok = bool(LOCATOR_RE.match(locator.strip()))
    if not locator_ok:
        add_violation(env, "LOCATOR_INVALID", target=file_rel,
                      expected="L行号 / P页码 / 段落号（如 L12、P3、5）",
                      actual=repr(locator), locator=label)
    confidence = citation.get("confidence")
    conf_ok = False
    if isinstance(confidence, str):
        conf_ok = confidence.strip().casefold() in CONFIDENCE_WORDS
    elif isinstance(confidence, (int, float)) and not isinstance(confidence, bool):
        conf_ok = 0.0 <= float(confidence) <= 1.0
    if not conf_ok:
        add_violation(env, "CONFIDENCE_MISSING", target=file_rel,
                      expected="高/中/低 或 0-1 数值", actual=repr(confidence),
                      locator=label)


def cmd_qa(env, ns):
    """问答证据核验：论断引用回链语料、置信度、不确定性分级。"""
    usage = "qa 需要 --answer <问答JSON> 与 --corpus <语料目录>"
    data = _require_json(ns, "answer", usage)
    corpus_real = _require_root(ns, "corpus", usage)
    if not isinstance(data, dict):
        fail_command("INPUT_SCHEMA_INVALID",
                     "answer 顶层必须是对象 {question, answer, claims, uncertainties?}",
                     {"got": type(data).__name__})
    answer_text = str(data.get("answer", "") or "")
    claims = data.get("claims")
    if not isinstance(claims, list) or not claims:
        add_violation(env, "CLAIM_NO_CITATION", target="claims",
                      expected="非空论断数组，每个论断至少一条引用",
                      actual="空或缺失")
        claims = claims if isinstance(claims, list) else []
    uncertainties = data.get("uncertainties")
    if uncertainties is None:
        uncertainties = []
    if not isinstance(uncertainties, list):
        add_violation(env, "UNCERTAINTY_INVALID", target="uncertainties",
                      expected="数组 [{kind, detail}]", actual=type(uncertainties).__name__)
        uncertainties = []
    declared_kinds = set()
    for ui, unc in enumerate(uncertainties):
        if not isinstance(unc, dict) or unc.get("kind") not in UNCERTAINTY_KINDS \
                or not str(unc.get("detail", "") or "").strip():
            add_violation(env, "UNCERTAINTY_INVALID", target="uncertainties[%d]" % ui,
                          expected="kind∈%s 且 detail 非空" % sorted(UNCERTAINTY_KINDS),
                          actual=repr(unc)[:80])
            continue
        declared_kinds.add(unc["kind"])

    n_citations = 0
    for ci, claim in enumerate(claims):
        label = "claims[%d]" % ci
        if not isinstance(claim, dict):
            add_violation(env, "CLAIM_INVALID", target=label,
                          expected="对象 {text, citations}", actual=type(claim).__name__)
            continue
        citations = claim.get("citations")
        if not isinstance(citations, list) or not citations:
            add_violation(env, "CLAIM_NO_CITATION", target=label,
                          expected="至少一条 citation", actual="空或缺失")
            continue
        for ei, citation in enumerate(citations):
            _check_qa_citation(env, corpus_real, citation,
                               "%s.citations[%d]" % (label, ei))
            n_citations += 1

    # ④ 不确定性分级：答案文本自认不确定却未声明分级 → 违例；
    #    引用回查失败/不可读时缺对应 kind → unchecked 提醒。
    hedged = any(word in answer_text for word in UNCERTAIN_WORDS_ZH) or \
        any(word in answer_text.casefold() for word in UNCERTAIN_WORDS_EN)
    if hedged and not uncertainties:
        add_violation(env, "UNCERTAINTY_UNGRADED", target="answer",
                      expected="uncertainties 分级声明（insufficient/conflicting/...）",
                      actual="答案含不确定措辞但 uncertainties 为空")
    failed_kinds = {v["code"] for v in env["violations"]}
    if "CITATION_NOT_FOUND" in failed_kinds and not (
            declared_kinds & {"insufficient", "conflicting"}):
        mark_unchecked(env, "uncertainties",
                       "存在引用回查失败但 uncertainties 未声明 insufficient/conflicting；"
                       "请人工分级补充")
    if any("无法以 UTF-8 读取" in u["reason"] for u in env["unchecked"]) \
            and "unreadable" not in declared_kinds:
        mark_unchecked(env, "uncertainties",
                       "存在不可读语料文件但 uncertainties 未声明 unreadable")

    env["metrics"].update({
        "claims": len(claims),
        "citations": n_citations,
        "uncertainties": len(uncertainties),
        "uncertainty_kinds": sorted(declared_kinds),
    })
    _finish(env, ns,
            "qa: 核验 %d 个论断 / %d 条引用，%d 条违例"
            % (len(claims), n_citations, len(env["violations"])),
            ["机器只核验引用存在性与坐标；论断-原文语义蕴含需逐条人工/模型复核，"
             "不宣称字符串匹配等于科学正确。"])


# ================================================================ notes

def cmd_notes(env, ns):
    """批注核验：类型枚举/来源回链/关联依据与落点/重复文献提示。"""
    usage = "notes 需要 --notes <批注JSON> 与 --corpus <语料目录>"
    data = _require_json(ns, "notes", usage)
    corpus_real = _require_root(ns, "corpus", usage)
    if isinstance(data, dict):
        notes = data.get("notes")
    else:
        notes = data
    if not isinstance(notes, list):
        fail_command("INPUT_SCHEMA_INVALID",
                     "notes 必须是数组或含 notes 数组的对象",
                     {"got": type(data).__name__})

    ids = {}
    per_file = {}
    link_count = 0
    for index, note in enumerate(notes):
        label = "notes[%d]" % index
        if not isinstance(note, dict):
            add_violation(env, "NOTE_INVALID", target=label,
                          expected="对象 {id, type, source, text, ...}",
                          actual=type(note).__name__)
            continue
        nid = str(note.get("id") or label)
        if nid in ids:
            mark_unchecked(env, nid, "批注 id 重复，锚点回溯不唯一；请人工改名")
        ids[nid] = note
        # ① 类型枚举
        if note.get("type") not in NOTE_TYPES:
            add_violation(env, "TYPE_INVALID", target=nid,
                          expected=sorted(NOTE_TYPES),
                          actual=repr(note.get("type")), locator=label)
        # ② 来源：source.file 在 corpus 内存在；逃逸硬拦截
        source = note.get("source")
        file_rel = source.get("file") if isinstance(source, dict) else None
        if not isinstance(file_rel, str) or not file_rel.strip():
            add_violation(env, "NOTE_NO_SOURCE", target=nid,
                          expected="source.file 非空相对路径", actual=repr(file_rel),
                          locator=label)
            continue
        resolved = _resolve_under(corpus_real, file_rel)
        if resolved is None:
            add_violation(env, "PATH_ESCAPE", target=nid,
                          expected="source.file realpath 落在 corpus 内",
                          actual="%s（越出 corpus）" % file_rel, locator=label)
            continue
        if not os.path.isfile(resolved):
            add_violation(env, "NOTE_NO_SOURCE", target=nid,
                          expected="corpus 内存在的来源文件",
                          actual="%s（不存在）" % file_rel, locator=label)
            continue
        per_file[file_rel] = per_file.get(file_rel, 0) + 1

    # ③ 关联：basis 非空；target_id 落在批注集合内
    for index, note in enumerate(notes):
        if not isinstance(note, dict):
            continue
        nid = str(note.get("id") or "notes[%d]" % index)
        links = note.get("links") or []
        if not isinstance(links, list):
            add_violation(env, "LINK_INVALID", target=nid,
                          expected="links 为数组", actual=type(links).__name__)
            continue
        for li, link in enumerate(links):
            llabel = "%s.links[%d]" % (nid, li)
            if not isinstance(link, dict):
                add_violation(env, "LINK_INVALID", target=llabel,
                              expected="对象 {target_id, basis}",
                              actual=type(link).__name__)
                continue
            link_count += 1
            if not str(link.get("basis", "") or "").strip():
                add_violation(env, "LINK_NO_BASIS", target=nid,
                              expected="basis 说明关联依据（不得只凭关键词重合）",
                              actual="空", locator=llabel)
            target_id = link.get("target_id")
            if target_id not in ids:
                add_violation(env, "LINK_TARGET_MISSING", target=nid,
                              expected="target_id 指向已存在批注 id",
                              actual=repr(target_id), locator=llabel)

    # ④ 重复文献提示：corpus 内同名文件多个哈希版本 → unchecked（不拦，只提示）
    by_name = {}
    for current, dirs, names in os.walk(corpus_real):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in names:
            full = os.path.join(current, name)
            if os.path.isfile(full) and not os.path.islink(full):
                by_name.setdefault(name, []).append(full)
    for name, paths in sorted(by_name.items()):
        if len(paths) < 2:
            continue
        hashes = set()
        for full in paths:
            try:
                hashes.add(sha256_file(full))
            except OSError:
                mark_unchecked(env, full, "文件不可读，未参与重复文献比对")
        if len(hashes) > 1:
            mark_unchecked(env, name,
                           "同名文件存在 %d 个不同哈希版本，疑似重复文献/版本未归并；"
                           "请人工确认 canonical 版本" % len(hashes))

    env["metrics"].update({
        "notes": len(notes),
        "links": link_count,
        "per_file": dict(sorted(per_file.items())),
        "source_files": len(per_file),
    })
    _finish(env, ns,
            "notes: 核验 %d 条批注 / %d 条关联（覆盖 %d 个来源文件），%d 条违例"
            % (len(notes), link_count, len(per_file), len(env["violations"])),
            ["unchecked 中的同名多哈希文献请人工归并版本后再挂批注；"
             "批注锚点语义（页/段是否与 text 对应）需抽样人工复核。"])
