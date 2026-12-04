#!/usr/bin/env python3
"""科研资料管理工具（纯 Python 标准库；所有日期均由调用者/系统如实生成）。

  inventory <dir> [--output inventory.json]
      清点文件、权限、完整 sha256、内容重复组、候选版本链和异常。
  checkmap <dir> --spec spec.json
      按目录正则、manifest_csv 和 required_meta 核验落库规范。
  mapmeta <input.csv> --map map.json --output manifest.csv
      批量字段映射，保留每个字段的列/常量/缺失出处；缺必填字段即失败。
  diff <old> <new> [--old-version V] [--new-version V]
      比较内容哈希；UTF-8 文本给 unified diff，二进制只报告哈希/大小差异。
  verify <dir> --manifest manifest.json|csv [--source-root src]
      逐文件复核路径、sha256、权限、来源定位、版本替代/副本关系和未登记文件；
      给 --source-root 时把 source_locator 回链到真实源文件，不回链即失败。
  archive <dir> --manifest manifest.json|csv --output archive.zip [--force]
      verify 全过后原子生成 ZIP，内嵌归档清单并回读校验 CRC；失败不留半截包。
  schema <result.json>
      校验结构化交付、可复跑 run 字段、完整哈希、版本、异常恢复和同输入增益对照。
  ingest <source_root> --library <dir> --plan plan.json|csv --log log.json [--resume]
      按 src->dst 计划批量入库：完整哈希核验、断点续传、重名冲突拒覆盖、
      空间不足整体拒绝、不安全目标路径拒绝；每个动作写日志，绝不静默跳过。
  extract <archive.zip> --output <dir> [--log log.json]
      安全展开压缩包：拒绝路径穿越/软链条目/损坏 CRC/异内容覆盖，修正中文名编码。
  clean <dir> [--apply]
      空目录清理：默认只演练列出；--apply 仅删空目录，逐条记录，不动文件与软链。
  index <manifest.json|csv> --output index.json
      由 manifest 实算可检索索引：字段填充率、别名组、版本链、项目/类型分桶。
  search <index.json> [--query TEXT] [--where field=value] [--sha HEXPREFIX]
      检索索引并给出命中出处；无命中如实报 no_match，不编造结果。
  gain --baseline base_result.json --skill skill_result.json [--output gain.json]
      同 case、同输入指纹、同权限才计算增益；指标由双方 manifest 实算，拒绝自报数字。
"""
import csv
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile

TOOL_VERSION = "2.1.0"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
# 写入前要求保留的最小剩余空间；可用环境变量按交接约定调大，绝不调小来绕过闸。
MIN_FREE_BYTES = int(os.environ.get("FILE_TOOL_MIN_FREE_BYTES", str(1 << 20)))
VER_TOKENS = re.compile(
    r"(?i)(?:[_\-\s]?(?:v|ver|rev|final|draft|copy)\d*|[_\-\s]?\(\d+\)|[_\-\s]?\d{8})"
)
MANIFEST_REQUIRED = ("path", "sha256", "size", "source", "source_locator", "version",
                     "collected_at", "project", "permissions")


def _emit(data, output=None):
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if output:
        parent = os.path.dirname(os.path.abspath(output))
        os.makedirs(parent, exist_ok=True)
        with open(output, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(json.dumps({"ok": data.get("ok", False), "output": output,
                          "report_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()},
                         ensure_ascii=False))
    else:
        print(text, end="")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _rel(path, root):
    return os.path.relpath(path, root).replace(os.sep, "/")


def _safe_rel(value):
    if not isinstance(value, str) or not value or value.startswith(("/", "\\")):
        return False
    normalized = value.replace("\\", "/")
    return normalized == value and all(part not in ("", ".", "..") for part in value.split("/"))


def _mode(value):
    return "%04o" % stat.S_IMODE(value)


def _inventory(root):
    files, by_hash, anomalies = [], {}, []
    empty_directories = []
    if not os.path.isdir(root):
        return {"ok": False, "error": "目录不存在或不是目录", "root": root}
    root = os.path.abspath(root)

    def onerror(exc):
        anomalies.append({"path": getattr(exc, "filename", root), "issue": "directory_unreadable",
                          "detail": str(exc), "recovery": "补充遍历权限后重跑 inventory"})

    for current, dirs, names in os.walk(root, onerror=onerror):
        kept_dirs = []
        for name in sorted(dirs):
            path = os.path.join(current, name)
            if os.path.islink(path):
                anomalies.append({"path": _rel(path, root), "issue": "directory_symlink",
                                  "recovery": "登记目标并改用实体目录，不归档软链"})
            else:
                kept_dirs.append(name)
        dirs[:] = kept_dirs
        if not dirs and not names:
            empty_directories.append(_rel(current, root))
        for name in sorted(names):
            path = os.path.join(current, name)
            rel = _rel(path, root)
            if os.path.islink(path):
                anomalies.append({"path": rel, "issue": "file_symlink",
                                  "recovery": "登记目标并改用实体文件，不归档软链"})
                continue
            try:
                info = os.stat(path)
                digest = _sha(path)
            except (OSError, ValueError) as exc:
                anomalies.append({"path": rel, "issue": "file_unreadable", "detail": str(exc),
                                  "recovery": "保留原件；授权或重新采集后重算哈希"})
                continue
            row = {"path": rel, "size": info.st_size, "ext": os.path.splitext(name)[1].lower(),
                   "sha256": digest, "empty": info.st_size == 0, "permissions": _mode(info.st_mode),
                   "mtime_ns": info.st_mtime_ns, "source": os.path.join(root, rel)}
            files.append(row)
            by_hash.setdefault(digest, []).append(row)

    duplicates = [{"sha256": digest, "files": sorted(row["path"] for row in rows),
                   "size": rows[0]["size"]}
                  for digest, rows in sorted(by_hash.items()) if len(rows) > 1]
    chains = {}
    for row in files:
        stem = os.path.splitext(os.path.basename(row["path"]))[0]
        base = re.sub(r"\s+", " ", VER_TOKENS.sub("", stem)).strip().lower()
        chains.setdefault(base, []).append(row)
    versions = []
    for base, rows in sorted(chains.items()):
        distinct = {row["sha256"]: row for row in rows}
        if len(distinct) < 2:
            continue  # 同 base 同内容只是重复，不能误报为版本。
        ordered = sorted(distinct.values(), key=lambda r: (r["mtime_ns"], r["path"]))
        versions.append({"base": base, "status": "candidate_requires_confirmation",
                         "current_candidate": ordered[-1]["path"],
                         "files": [{"path": r["path"], "sha256": r["sha256"],
                                    "mtime_ns": r["mtime_ns"]} for r in ordered],
                         "basis": ["normalized_base", "distinct_sha256", "mtime_ns"],
                         "caution": "候选 current 仅按时间排序；须结合任务规则/版本说明确认"})
    result = {"ok": not anomalies, "tool_version": TOOL_VERSION, "root": root,
              "n_files": len(files), "total_bytes": sum(row["size"] for row in files),
              "by_ext": {ext: sum(1 for row in files if row["ext"] == ext)
                         for ext in sorted({row["ext"] for row in files})},
              "files": sorted(files, key=lambda row: row["path"]),
              "duplicate_groups": duplicates, "version_chains": versions,
              "empty_files": [row["path"] for row in files if row["empty"]],
              "empty_directories": empty_directories, "anomalies": anomalies}
    canonical = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    result["inventory_sha256"] = hashlib.sha256(canonical).hexdigest()
    return result


def cmd_inventory(root, output=None):
    result = _inventory(root)
    _emit(result, output)
    return 0 if result.get("ok") else 1


def cmd_checkmap(root, spec_path):
    try:
        with open(spec_path, encoding="utf-8") as fh:
            spec = json.load(fh)
        patterns = [re.compile(pattern) for pattern in spec.get("path_patterns", [])]
    except (OSError, ValueError, re.error) as exc:
        _emit({"ok": False, "error": "spec 无法读取或解析", "detail": str(exc)})
        return 2
    required = spec.get("required_meta", [])
    manifest = {}
    mf = spec.get("manifest_csv")
    if mf:
        if not os.path.isabs(mf):
            mf = os.path.join(os.path.dirname(os.path.abspath(spec_path)), mf)
        if os.path.isfile(mf):
            with open(mf, encoding="utf-8-sig", newline="") as fh:
                for row in csv.DictReader(fh):
                    manifest[row.get("path", "")] = row
        elif required:
            _emit({"ok": False, "error": "manifest_csv 不存在", "manifest_csv": mf})
            return 1
    path_violations, missing_meta, missing = [], [], []
    for current, _, names in os.walk(root):
        for name in names:
            rel = _rel(os.path.join(current, name), root)
            if patterns and not any(pattern.fullmatch(rel) for pattern in patterns):
                path_violations.append(rel)
            row = manifest.get(rel)
            if required:
                if row is None:
                    missing.append(rel)
                else:
                    for key in required:
                        if not str(row.get(key, "")).strip():
                            missing_meta.append({"path": rel, "missing_meta": key})
    result = {"ok": not path_violations and not missing_meta and not missing,
              "path_violations": sorted(path_violations), "missing_meta": missing_meta,
              "no_manifest_row": sorted(missing), "checked_patterns": len(patterns),
              "required_meta": required}
    _emit(result)
    return 0 if result["ok"] else 1


def cmd_mapmeta(input_csv, map_path, output):
    try:
        with open(map_path, encoding="utf-8") as fh:
            config = json.load(fh)
        with open(input_csv, encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            rows = list(reader)
            original_fields = reader.fieldnames or []
    except (OSError, ValueError, csv.Error) as exc:
        _emit({"ok": False, "error": "输入 CSV 或映射 JSON 无法读取", "detail": str(exc)})
        return 2
    column_map = config.get("column_map", {})
    constants = config.get("constants", {})
    required = config.get("required", list(MANIFEST_REQUIRED))
    allow_unknown = set(config.get("allow_unknown", []))
    fields = list(config.get("output_fields", MANIFEST_REQUIRED))
    for extra in ("mapping_version", "field_provenance"):
        if extra not in fields:
            fields.append(extra)
    output_rows, anomalies = [], []
    seen = {}
    for line_no, source_row in enumerate(rows, 2):
        target, provenance = {}, {}
        for field in fields:
            if field in ("mapping_version", "field_provenance"):
                continue
            if field in column_map:
                source_column = column_map[field]
                value = source_row.get(source_column, "") if source_column in original_fields else ""
                provenance[field] = {"kind": "column", "column": source_column,
                                     "input": os.path.basename(input_csv), "line": line_no}
            elif field in constants:
                value = constants[field]
                provenance[field] = {"kind": "constant", "mapping": os.path.basename(map_path),
                                     "mapping_version": str(config.get("mapping_version", ""))}
            else:
                value = source_row.get(field, "")
                provenance[field] = {"kind": "column", "column": field,
                                     "input": os.path.basename(input_csv), "line": line_no}
            value = "" if value is None else str(value).strip()
            if field in required and not value:
                if field in allow_unknown:
                    value = "unknown"
                    provenance[field] = {"kind": "unresolved", "input": os.path.basename(input_csv),
                                         "line": line_no, "reason": "源字段为空且映射允许 unknown"}
                    anomalies.append({"line": line_no, "path": target.get("path", ""),
                                      "issue": "metadata_unknown", "field": field,
                                      "recovery": "向资料提供方补录；不得推测填充"})
                else:
                    anomalies.append({"line": line_no, "path": target.get("path", ""),
                                      "issue": "required_metadata_missing", "field": field,
                                      "recovery": "补齐源列/常量映射后重跑 mapmeta"})
            target[field] = value
        target["mapping_version"] = str(config.get("mapping_version", ""))
        target["field_provenance"] = json.dumps(provenance, ensure_ascii=False, sort_keys=True)
        path = target.get("path", "")
        if path:
            if path in seen:
                anomalies.append({"line": line_no, "path": path, "issue": "duplicate_manifest_path",
                                  "first_line": seen[path], "recovery": "解决重名冲突，不覆盖前行"})
            else:
                seen[path] = line_no
        output_rows.append(target)
    try:
        parent = os.path.dirname(os.path.abspath(output))
        os.makedirs(parent, exist_ok=True)
        with open(output, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(output_rows)
    except OSError as exc:
        _emit({"ok": False, "error": "manifest 写入失败", "detail": str(exc), "anomalies": anomalies})
        return 2
    fatal = [a for a in anomalies if a["issue"] != "metadata_unknown"]
    result = {"ok": not fatal, "row_count": len(output_rows), "output": output,
              "mapping_version": str(config.get("mapping_version", "")),
              "anomaly_count": len(anomalies), "anomalies": anomalies,
              "status": "issues" if anomalies and not fatal else ("failed" if fatal else "pass")}
    _emit(result)
    return 0 if result["ok"] else 1


def cmd_diff(old, new, old_version=None, new_version=None):
    try:
        old_info, new_info = os.stat(old), os.stat(new)
        old_sha, new_sha = _sha(old), _sha(new)
    except OSError as exc:
        _emit({"ok": False, "error": "版本文件不可读", "detail": str(exc)})
        return 2
    result = {"ok": True, "identical": old_sha == new_sha,
              "old": {"path": old, "sha256": old_sha, "size": old_info.st_size,
                      "mtime_ns": old_info.st_mtime_ns, "version": old_version},
              "new": {"path": new, "sha256": new_sha, "size": new_info.st_size,
                      "mtime_ns": new_info.st_mtime_ns, "version": new_version},
              "relation": "duplicate" if old_sha == new_sha else "content_differs"}
    if not result["identical"]:
        try:
            with open(old, encoding="utf-8") as fh:
                old_lines = fh.readlines()
            with open(new, encoding="utf-8") as fh:
                new_lines = fh.readlines()
            changes = list(difflib.unified_diff(old_lines, new_lines, fromfile=old, tofile=new))
            result.update({"kind": "text", "diff_lines": changes,
                           "added_lines": sum(1 for line in changes if line.startswith("+") and not line.startswith("+++")),
                           "deleted_lines": sum(1 for line in changes if line.startswith("-") and not line.startswith("---"))})
        except UnicodeDecodeError:
            result.update({"kind": "binary_or_non_utf8", "diff_lines": [],
                           "note": "内容哈希不同；二进制差异需原格式工具复核，不伪造逐行差异"})
    else:
        result.update({"kind": "identical_content", "diff_lines": [], "added_lines": 0, "deleted_lines": 0})
    _emit(result)
    return 0


def _load_manifest(path):
    if path.lower().endswith(".csv"):
        with open(path, encoding="utf-8-sig", newline="") as fh:
            return list(csv.DictReader(fh))
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    rows = data.get("manifest") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("manifest 必须是数组或含 manifest 数组的对象")
    return rows


def _resolve_under(root, rel):
    """把相对定位符解析为 root 内绝对路径；越界返回 None。"""
    if not isinstance(rel, str) or not rel.strip():
        return None
    normalized = rel.replace("\\", "/")
    if normalized.startswith("/"):
        return None
    absolute = os.path.abspath(os.path.join(root, *[p for p in normalized.split("/") if p not in ("", ".")]))
    if any(part == ".." for part in os.path.relpath(absolute, root).split(os.sep)):
        return None
    return absolute


def _base_name(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    return re.sub(r"\s+", " ", VER_TOKENS.sub("", stem)).strip().lower() or stem.lower()


def _verify(root, manifest_path, source_root=None):
    errors, hash_mismatches, permission_mismatches, source_errors, version_errors = [], [], [], [], []
    locator_errors, duplicate_errors = [], []
    try:
        rows = _load_manifest(manifest_path)
    except (OSError, ValueError, csv.Error) as exc:
        return {"ok": False, "errors": [{"issue": "manifest_unreadable", "detail": str(exc)}]}
    root = os.path.abspath(root)
    if source_root is not None and not os.path.isdir(source_root):
        return {"ok": False, "errors": [{"issue": "source_root_unreadable", "source_root": source_root,
                                         "recovery": "确认源批次路径或去掉 --source-root，不得伪造来源"}]}
    expected = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append({"issue": "manifest_row_not_object", "row": index})
            continue
        path = row.get("path", "")
        if not _safe_rel(path):
            errors.append({"issue": "unsafe_or_empty_path", "row": index, "path": path})
            continue
        if path in expected:
            errors.append({"issue": "duplicate_manifest_path", "path": path})
            continue
        expected[path] = row
        for field in ("sha256", "source", "source_locator", "version", "permissions"):
            if not str(row.get(field, "") or "").strip():
                errors.append({"issue": "missing_manifest_field", "path": path, "field": field})
        digest = str(row.get("sha256", "")).lower()
        if not SHA256_RE.fullmatch(digest):
            errors.append({"issue": "invalid_sha256", "path": path})
        absolute = os.path.abspath(os.path.join(root, *path.split("/")))
        if os.path.commonpath([root, absolute]) != root:
            errors.append({"issue": "path_escapes_root", "path": path})
            continue
        if not os.path.isfile(absolute) or os.path.islink(absolute):
            errors.append({"issue": "manifest_file_missing_or_symlink", "path": path,
                           "recovery": "从 source_locator 恢复后重跑 verify"})
            continue
        try:
            actual = _sha(absolute)
            actual_mode = _mode(os.stat(absolute).st_mode)
        except OSError as exc:
            errors.append({"issue": "file_unreadable", "path": path, "detail": str(exc),
                           "recovery": "授权后重跑；不计为通过"})
            continue
        if SHA256_RE.fullmatch(digest) and actual != digest:
            hash_mismatches.append({"path": path, "expected_sha256": digest, "actual_sha256": actual,
                                    "status": "corrupt", "recovery": "保留原件，从 source_locator 重新采集"})
        expected_mode = str(row.get("permissions", "")).strip()
        if re.fullmatch(r"(?:0o)?[0-7]{3,4}", expected_mode):
            normalized = expected_mode[2:] if expected_mode.startswith("0o") else expected_mode
            normalized = normalized.zfill(4)
            if actual_mode != normalized:
                permission_mismatches.append({"path": path, "expected": normalized, "actual": actual_mode,
                                              "recovery": "按交接约定 chmod 后复跑，或记录获批的权限差异"})
        elif expected_mode:
            errors.append({"issue": "invalid_permissions", "path": path, "value": expected_mode})
        if row.get("size") not in (None, ""):
            try:
                expected_size = int(row["size"])
                if expected_size != os.path.getsize(absolute):
                    errors.append({"issue": "size_mismatch", "path": path, "expected": expected_size,
                                   "actual": os.path.getsize(absolute)})
            except (ValueError, OSError):
                errors.append({"issue": "invalid_size", "path": path, "value": row.get("size")})
    actual_files = set()
    for current, dirs, names in os.walk(root):
        dirs[:] = [name for name in dirs if not os.path.islink(os.path.join(current, name))]
        for name in names:
            path = os.path.join(current, name)
            if not os.path.islink(path):
                actual_files.add(_rel(path, root))
    unlisted = sorted(actual_files - set(expected))
    for path in unlisted:
        errors.append({"issue": "unlisted_file", "path": path, "recovery": "补 manifest 行后重跑 verify"})
    for row in rows:
        if not isinstance(row, dict):
            continue
        path, old = row.get("path"), row.get("supersedes")
        if old:
            if old not in expected:
                version_errors.append({"path": path, "issue": "supersedes_not_in_manifest", "supersedes": old})
            elif old == path:
                version_errors.append({"path": path, "issue": "version_self_cycle"})
            elif row.get("sha256") == expected[old].get("sha256"):
                version_errors.append({"path": path, "issue": "supersedes_identical_content", "supersedes": old,
                                       "recovery": "改记 duplicate_of，不得把相同内容伪装成新版本"})
        dup = row.get("duplicate_of")
        if dup:
            if dup not in expected:
                duplicate_errors.append({"path": path, "issue": "duplicate_of_not_in_manifest",
                                         "duplicate_of": dup,
                                         "recovery": "指向 manifest 内的保留件路径，不得悬空引用"})
            elif dup == path:
                duplicate_errors.append({"path": path, "issue": "duplicate_self_cycle"})
            elif row.get("sha256") != expected[dup].get("sha256"):
                duplicate_errors.append({"path": path, "issue": "duplicate_of_content_differs",
                                         "duplicate_of": dup,
                                         "recovery": "内容不同不能记 duplicate；改记 supersedes 或删除该字段"})
    if source_root is not None:
        source_root = os.path.abspath(source_root)
        for row in rows:
            if not isinstance(row, dict):
                continue
            locator = row.get("source_locator", "")
            resolved = _resolve_under(source_root, locator)
            if resolved is None:
                locator_errors.append({"path": row.get("path"), "issue": "source_locator_not_resolvable",
                                       "source_locator": locator,
                                       "recovery": "把 source_locator 写成源批次根内的相对路径，不得绝对化或越界"})
                continue
            if not os.path.isfile(resolved) or os.path.islink(resolved):
                locator_errors.append({"path": row.get("path"), "issue": "source_locator_missing_file",
                                       "source_locator": locator,
                                       "recovery": "按交接记录找回原始文件；找不到则标 partial，不得虚构来源"})
                continue
            digest = str(row.get("sha256", "")).lower()
            try:
                actual = _sha(resolved)
            except OSError as exc:
                locator_errors.append({"path": row.get("path"), "issue": "source_file_unreadable",
                                       "source_locator": locator, "detail": str(exc),
                                       "recovery": "授权读取源文件后重跑 verify，不得跳过来源核验"})
                continue
            if SHA256_RE.fullmatch(digest) and actual != digest:
                locator_errors.append({"path": row.get("path"), "issue": "source_locator_content_mismatch",
                                       "source_locator": locator, "expected_sha256": digest,
                                       "actual_sha256": actual,
                                       "recovery": "定位符指向的源文件与入库内容不一致；重新定位或重采，不得改哈希凑数"})
    errors.extend(hash_mismatches)
    errors.extend(permission_mismatches)
    errors.extend(source_errors)
    errors.extend(version_errors)
    errors.extend(locator_errors)
    errors.extend(duplicate_errors)
    return {"ok": not errors, "root": root, "manifest": os.path.abspath(manifest_path),
            "manifest_sha256": _sha(manifest_path), "checked_files": len(expected),
            "source_root": source_root, "source_checked_files": len(rows) if source_root else 0,
            "unlisted_files": unlisted, "hash_mismatches": hash_mismatches,
            "permission_mismatches": permission_mismatches, "source_errors": source_errors,
            "version_errors": version_errors, "locator_errors": locator_errors,
            "duplicate_errors": duplicate_errors, "errors": errors,
            "status": "pass" if not errors else "issues"}


def cmd_verify(root, manifest_path, source_root=None):
    result = _verify(root, manifest_path, source_root)
    _emit(result)
    return 0 if result.get("ok") else 1


def cmd_archive(root, manifest_path, output, force=False):
    result = _verify(root, manifest_path)
    if not result.get("ok"):
        _emit({"ok": False, "error": "verify 未通过，拒绝生成归档包", "verification": result})
        return 1
    root, output = os.path.abspath(root), os.path.abspath(output)
    if os.path.commonpath([root, output]) == root:
        _emit({"ok": False, "error": "归档包必须输出到资料根目录之外，避免自包含"})
        return 2
    if os.path.exists(output) and not force:
        _emit({"ok": False, "error": "输出已存在；确认后使用 --force，禁止静默覆盖", "output": output})
        return 1
    rows = _load_manifest(manifest_path)
    total_bytes = 0
    for row in rows:
        try:
            total_bytes += int(row.get("size", 0) or 0)
        except (TypeError, ValueError):
            total_bytes += os.path.getsize(os.path.join(root, *row["path"].split("/")))
    try:
        free = shutil.disk_usage(os.path.dirname(output) or ".").free
    except OSError as exc:
        _emit({"ok": False, "error": "无法读取目标盘剩余空间", "detail": str(exc)})
        return 2
    if free < total_bytes + MIN_FREE_BYTES:
        _emit({"ok": False, "error": "存储空间不足，拒绝生成半截归档包",
               "required_bytes": total_bytes + MIN_FREE_BYTES, "free_bytes": free,
               "recovery": "清理可再生临时文件或扩容后原子重跑；不留下宣称完整的半截包"})
        return 1
    archive_manifest = {"archive_format": "zip", "tool_version": TOOL_VERSION,
                        "created_at": _utc_now(), "source_manifest_sha256": _sha(manifest_path),
                        "root_name": os.path.basename(root), "file_count": len(rows), "files": rows}
    temp_path = None
    try:
        os.makedirs(os.path.dirname(output), exist_ok=True)
        fd, temp_path = tempfile.mkstemp(prefix=".archive-", suffix=".zip", dir=os.path.dirname(output))
        os.close(fd)
        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            for row in sorted(rows, key=lambda item: item["path"]):
                path = row["path"]
                zf.write(os.path.join(root, *path.split("/")), arcname="library/" + path)
            payload = json.dumps(archive_manifest, ensure_ascii=False, indent=2, sort_keys=True)
            zf.writestr("archive_manifest.json", payload.encode("utf-8"))
        with zipfile.ZipFile(temp_path, "r") as zf:
            bad = zf.testzip()
            if bad:
                raise OSError("ZIP CRC 校验失败: " + bad)
            names = zf.namelist()
        os.replace(temp_path, output)
        temp_path = None
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
        _emit({"ok": False, "error": "归档失败，临时包已清理", "detail": str(exc)})
        return 2
    _emit({"ok": True, "archive": output, "archive_sha256": _sha(output),
           "file_count": len(rows), "zip_entries": len(names), "crc_verified": True,
           "manifest_sha256": archive_manifest["source_manifest_sha256"]})
    return 0


def _load_plan(plan_path):
    if plan_path.lower().endswith(".csv"):
        with open(plan_path, encoding="utf-8-sig", newline="") as fh:
            rows = [{"src": row.get("src", ""), "dst": row.get("dst", "")} for row in csv.DictReader(fh)]
    else:
        with open(plan_path, encoding="utf-8") as fh:
            data = json.load(fh)
        rows = data.get("plan") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("plan 必须是数组或含 plan 数组的对象")
    return rows


def cmd_ingest(source_root, library, plan_path, log_path, resume=False):
    try:
        plan = _load_plan(plan_path)
    except (OSError, ValueError, csv.Error) as exc:
        _emit({"ok": False, "error": "入库计划无法读取", "detail": str(exc)})
        return 2
    source_root = os.path.abspath(source_root)
    library = os.path.abspath(library)
    if not os.path.isdir(source_root):
        _emit({"ok": False, "error": "源批次目录不存在或不可读", "source_root": source_root})
        return 2
    previous = {}
    if resume and os.path.isfile(log_path):
        try:
            with open(log_path, encoding="utf-8") as fh:
                old_log = json.load(fh)
            for entry in old_log.get("entries", []):
                if entry.get("result") == "ok":
                    previous[(entry.get("src"), entry.get("dst"))] = entry
        except (OSError, ValueError):
            _emit({"ok": False, "error": "续传日志损坏，拒绝猜测断点；修复日志或去掉 --resume 全量重跑"})
            return 2
    entries, failures, blocked = [], [], []
    pending_bytes = 0
    # 预检：fatal（不安全路径/内容冲突/空间不足）整批中止；blocked（缺件/不可读）
    # 逐条登记后继续其余条目，最终以 partial 交付，绝不把缺失写成完成。
    prepared = []
    for index, row in enumerate(plan):
        src_rel, dst_rel = str(row.get("src", "")), str(row.get("dst", ""))
        if not _safe_rel(dst_rel):
            failures.append({"index": index, "src": src_rel, "dst": dst_rel, "issue": "unsafe_target_path",
                             "recovery": "目标必须是库内安全相对路径；禁止绝对路径与 .."})
            continue
        src_abs = os.path.abspath(os.path.join(source_root, *src_rel.split("/")))
        if os.path.commonpath([source_root, src_abs]) != source_root or not _safe_rel(src_rel):
            failures.append({"index": index, "src": src_rel, "issue": "unsafe_source_path",
                             "recovery": "源路径必须在源批次根内"})
            continue
        if not os.path.isfile(src_abs) or os.path.islink(src_abs):
            blocked.append({"index": index, "src": src_rel, "dst": dst_rel,
                            "issue": "source_missing_or_symlink", "status": "blocked",
                            "recovery": "向提供方补件；软链先换实体文件；不把缺失写成完成"})
            continue
        try:
            size = os.path.getsize(src_abs)
            digest = _sha(src_abs)
        except OSError as exc:
            blocked.append({"index": index, "src": src_rel, "dst": dst_rel,
                            "issue": "source_unreadable", "status": "blocked", "detail": str(exc),
                            "recovery": "授权读取后重跑 ingest；不静默跳过"})
            continue
        dst_abs = os.path.abspath(os.path.join(library, *dst_rel.split("/")))
        if os.path.exists(dst_abs):
            try:
                existing = _sha(dst_abs)
            except OSError as exc:
                failures.append({"index": index, "src": src_rel, "dst": dst_rel,
                                 "issue": "target_unreadable", "detail": str(exc)})
                continue
            if existing != digest:
                failures.append({"index": index, "src": src_rel, "dst": dst_rel,
                                 "issue": "name_conflict_content_differs",
                                 "existing_sha256": existing, "incoming_sha256": digest,
                                 "recovery": "先比哈希定关系：同内容记 duplicate_of，不同内容按 supersedes 归位；禁止覆盖"})
                continue
            entries.append({"src": src_rel, "dst": dst_rel, "sha256": digest, "size": size,
                            "action": "reuse", "result": "ok",
                            "note": "目标已有相同内容，记 duplicate 复用，不重复写入",
                            "timestamp": _utc_now()})
            continue
        prepared.append({"index": index, "src": src_rel, "dst": dst_rel, "src_abs": src_abs,
                         "dst_abs": dst_abs, "sha256": digest, "size": size})
        pending_bytes += size
    if failures:  # 不安全路径或重名冲突：整批中止，先修计划再重跑
        log = {"ok": False, "aborted": True, "tool_version": TOOL_VERSION,
               "source_root": source_root, "library": library, "plan": os.path.abspath(plan_path),
               "copied": 0, "resumed": 0, "reused": 0, "blocked": blocked,
               "failed_or_blocked": failures + blocked,
               "entries": entries, "operations": []}
        parent = os.path.dirname(os.path.abspath(log_path))
        os.makedirs(parent, exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(log, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        _emit({"ok": False, "aborted": True, "copied": 0,
               "error": "入库计划预检失败，整批中止，未写入任何文件；修复计划后重跑",
               "failed_or_blocked": failures + blocked, "log": os.path.abspath(log_path)})
        return 1
    try:
        free = shutil.disk_usage(library if os.path.isdir(library) else os.path.dirname(library) or ".").free
    except OSError as exc:
        _emit({"ok": False, "error": "无法读取目标盘剩余空间", "detail": str(exc)})
        return 2
    if free < pending_bytes + MIN_FREE_BYTES:
        _emit({"ok": False, "error": "存储空间不足，整体拒绝入库，不留半截批次",
               "required_bytes": pending_bytes + MIN_FREE_BYTES, "free_bytes": free,
               "recovery": "清理可再生临时文件或扩容后重跑 ingest；支持 --resume 续传"})
        return 1
    copied = resumed = 0
    for item in prepared:
        key = (item["src"], item["dst"])
        old = previous.get(key)
        if old and old.get("sha256") == item["sha256"] and os.path.isfile(item["dst_abs"]):
            try:
                still_ok = _sha(item["dst_abs"]) == item["sha256"]
            except OSError:
                still_ok = False
            if still_ok:
                entries.append({"src": item["src"], "dst": item["dst"], "sha256": item["sha256"],
                                "size": item["size"], "action": "resume_skip", "result": "ok",
                                "note": "断点续传：目标已核验一致，跳过重写",
                                "timestamp": _utc_now()})
                resumed += 1
                continue
        try:
            os.makedirs(os.path.dirname(item["dst_abs"]), exist_ok=True)
            fd, temp_path = tempfile.mkstemp(prefix=".ingest-", dir=os.path.dirname(item["dst_abs"]))
            os.close(fd)
            try:
                shutil.copy2(item["src_abs"], temp_path)
                if _sha(temp_path) != item["sha256"]:
                    raise OSError("复制后哈希不一致，落库内容不可信")
                os.replace(temp_path, item["dst_abs"])
            except (OSError, ValueError):
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
                raise
        except OSError as exc:
            entries.append({"src": item["src"], "dst": item["dst"], "sha256": item["sha256"],
                            "size": item["size"], "action": "copy", "result": "failed",
                            "detail": str(exc),
                            "recovery": "中断后用 --resume 续传；失败条目不计入完成",
                            "timestamp": _utc_now()})
            failures.append({"index": item["index"], "src": item["src"], "issue": "copy_failed",
                             "detail": str(exc)})
            break  # 中断即停，剩余条目不假装完成
        entries.append({"src": item["src"], "dst": item["dst"], "sha256": item["sha256"],
                        "size": item["size"], "action": "copy", "result": "ok",
                        "timestamp": _utc_now()})
        copied += 1
    merged = {}
    for entry in entries:
        merged[(entry["src"], entry["dst"])] = entry
    for key, old in previous.items():
        if key not in merged:
            merged[key] = old
    status = "pass" if not failures and not blocked else "partial"
    log = {"ok": not failures and not blocked, "status": status, "tool_version": TOOL_VERSION,
           "source_root": source_root, "library": library, "plan": os.path.abspath(plan_path),
           "resume": resume,
           "copied": copied, "resumed": resumed, "reused": sum(1 for e in entries if e["action"] == "reuse"),
           "blocked": blocked,
           "failed_or_blocked": failures + blocked, "entries": sorted(merged.values(), key=lambda e: e["dst"]),
           "operations": [{"action": e["action"], "src": e["src"], "dst": e["dst"],
                           "result": e["result"], "operator": "agent",
                           "timestamp": e["timestamp"]} for e in sorted(merged.values(), key=lambda e: e["dst"])]}
    parent = os.path.dirname(os.path.abspath(log_path))
    os.makedirs(parent, exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(log, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    _emit({"ok": log["ok"], "status": status, "copied": copied, "resumed": resumed,
           "reused": log["reused"], "blocked": blocked,
           "failed_or_blocked": failures + blocked, "log": os.path.abspath(log_path),
           "log_sha256": _sha(log_path)})
    return 0 if log["ok"] else 1


def _zip_name(info):
    name = info.filename
    if not (info.flag_bits & 0x800):  # 非 UTF-8 标记：尝试从 cp437 误码中还原中文名
        try:
            raw = name.encode("cp437")
        except UnicodeEncodeError:
            return name, False
        for codec in ("utf-8", "gbk"):
            try:
                recovered = raw.decode(codec)
            except UnicodeDecodeError:
                continue
            if recovered != name:
                return recovered, True
    return name, False


def cmd_extract(archive_path, output_dir, log_path=None):
    try:
        zf = zipfile.ZipFile(archive_path)
    except (OSError, zipfile.BadZipFile) as exc:
        _emit({"ok": False, "error": "压缩包不可读或损坏", "detail": str(exc)})
        return 2
    with zf:
        try:
            bad = zf.testzip()
        except (OSError, zipfile.BadZipFile) as exc:
            _emit({"ok": False, "error": "压缩包 CRC 校验失败，拒绝展开损坏内容", "detail": str(exc),
                   "recovery": "从来源重传压缩包；不得展开后声称完整"})
            return 1
        if bad:
            _emit({"ok": False, "error": "压缩包 CRC 校验失败，拒绝展开损坏内容", "bad_entry": bad,
                   "recovery": "从来源重传压缩包；不得展开后声称完整"})
            return 1
        output_dir = os.path.abspath(output_dir)
        entries, failures = [], []
        for info in zf.infolist():
            if info.is_dir():
                continue
            name, recovered = _zip_name(info)
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                failures.append({"entry": name, "issue": "zip_symlink_entry",
                                 "recovery": "软链条目不入库，要求提供方给实体文件"})
                continue
            normalized = name.replace("\\", "/")
            if normalized.startswith("/") or ":" in normalized.split("/")[0] \
                    or any(part in ("", ".", "..") for part in normalized.split("/")):
                failures.append({"entry": name, "issue": "zip_unsafe_path",
                                 "recovery": "拒绝路径穿越条目；不重定向到库外"})
                continue
            target = os.path.abspath(os.path.join(output_dir, *normalized.split("/")))
            if os.path.commonpath([output_dir, target]) != output_dir:
                failures.append({"entry": name, "issue": "zip_unsafe_path",
                                 "recovery": "拒绝路径穿越条目；不重定向到库外"})
                continue
            try:
                data = zf.read(info)
            except (OSError, zipfile.BadZipFile) as exc:
                failures.append({"entry": name, "issue": "zip_entry_read_failed", "detail": str(exc),
                                 "recovery": "条目读取失败，拒绝展开；从来源重传压缩包"})
                continue
            digest = hashlib.sha256(data).hexdigest()
            if os.path.exists(target):
                if _sha(target) == digest:
                    entries.append({"entry": name, "path": normalized, "sha256": digest,
                                    "size": len(data), "result": "ok", "action": "reuse",
                                    "encoding_recovered": recovered,
                                    "note": "已存在相同内容，不重复写入", "timestamp": _utc_now()})
                    continue
                failures.append({"entry": name, "path": normalized, "issue": "extract_conflict_content_differs",
                                 "existing_sha256": _sha(target), "incoming_sha256": digest,
                                 "recovery": "重名不同内容禁止覆盖；按 supersedes 归位或换目标名后重跑"})
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(data)
            entries.append({"entry": name, "path": normalized, "sha256": digest, "size": len(data),
                            "result": "ok", "action": "extract", "encoding_recovered": recovered,
                            "timestamp": _utc_now()})
    result = {"ok": not failures, "archive": os.path.abspath(archive_path), "output_dir": output_dir,
              "extracted": sum(1 for e in entries if e["action"] == "extract"),
              "reused": sum(1 for e in entries if e["action"] == "reuse"),
              "failures": failures, "entries": entries}
    if log_path:
        parent = os.path.dirname(os.path.abspath(log_path))
        os.makedirs(parent, exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    _emit(result)
    return 0 if result["ok"] else 1


def cmd_clean(root, apply=False):
    if not os.path.isdir(root):
        _emit({"ok": False, "error": "目录不存在或不可读", "root": root})
        return 2
    root = os.path.abspath(root)
    empty, actions = [], []
    # topdown=False 保证先处理子目录；apply 时用实时 listdir，子目录删空后父目录同轮级联清理。
    for current, dirs, names in os.walk(root, topdown=False):
        if os.path.islink(current) or current == root:
            continue
        try:
            still_empty = not os.listdir(current)
        except OSError:
            continue
        if not still_empty:
            continue
        rel = _rel(current, root)
        empty.append(rel)
        if apply:
            try:
                os.rmdir(current)
                actions.append({"action": "rmdir", "path": rel, "result": "ok",
                                "operator": "agent", "timestamp": _utc_now()})
            except OSError as exc:
                actions.append({"action": "rmdir", "path": rel, "result": "failed",
                                "detail": str(exc), "operator": "agent", "timestamp": _utc_now()})
    failed = [a for a in actions if a["result"] != "ok"]
    _emit({"ok": not failed, "apply": apply, "empty_directories": sorted(empty),
           "removed": [a["path"] for a in actions if a["result"] == "ok"],
           "actions": actions,
           "note": "只删空目录；文件、软链、非空目录一律不动" if apply
                   else "演练模式：未删除任何目录；确认后加 --apply"})
    return 0 if not failed else 1


def cmd_index(manifest_path, output=None):
    try:
        rows = _load_manifest(manifest_path)
    except (OSError, ValueError, csv.Error) as exc:
        _emit({"ok": False, "error": "manifest 无法读取", "detail": str(exc)})
        return 2
    rows = [row for row in rows if isinstance(row, dict)]
    fields = sorted({key for row in rows for key in row} | set(MANIFEST_REQUIRED))
    fill = {}
    for field in fields:
        filled = sum(1 for row in rows
                     if str(row.get(field, "")).strip() and str(row.get(field, "")).strip() != "unknown")
        fill[field] = {"filled": filled, "total": len(rows),
                       "rate": (filled / len(rows)) if rows else None}
    by_hash = {}
    for row in rows:
        by_hash.setdefault(str(row.get("sha256", "")).lower(), []).append(row.get("path", ""))
    duplicate_groups = [{"sha256": digest, "files": sorted(paths)}
                        for digest, paths in sorted(by_hash.items())
                        if len(paths) > 1 and SHA256_RE.fullmatch(digest)]
    bases = {}
    for row in rows:
        bases.setdefault(_base_name(str(row.get("path", ""))), []).append(row)
    chains = []
    for base, members in sorted(bases.items()):
        distinct = {str(m.get("sha256", "")).lower(): m for m in members}
        if len(distinct) < 2:
            continue
        superseded = {m.get("supersedes") for m in members if m.get("supersedes")}
        currents = [m.get("path") for m in members if m.get("path") not in superseded]
        chains.append({"base": base,
                       "files": sorted(m.get("path", "") for m in distinct.values()),
                       "current": currents[0] if len(currents) == 1 else None,
                       "note": "current 由 supersedes 链推导；多候选时需人工确认" if len(currents) != 1
                               else "current 由 supersedes 链推导"})
    entries = []
    for row in rows:
        path = str(row.get("path", ""))
        tokens = {token.lower() for token in re.split(r"[^\w一-鿿]+", path) if token}
        for field in ("project", "source", "version"):
            value = str(row.get(field, "")).strip().lower()
            if value:
                tokens.add(value)
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        if ext:
            tokens.add(ext)
        entries.append({"path": path, "sha256": str(row.get("sha256", "")).lower(),
                        "ext": ext, "project": row.get("project", ""), "source": row.get("source", ""),
                        "version": row.get("version", ""), "source_locator": row.get("source_locator", ""),
                        "supersedes": row.get("supersedes", ""), "duplicate_of": row.get("duplicate_of", ""),
                        "tokens": sorted(tokens)})
    result = {"ok": True, "tool_version": TOOL_VERSION, "manifest": os.path.abspath(manifest_path),
              "manifest_sha256": _sha(manifest_path), "n_files": len(rows),
              "field_fill": fill,
              "by_ext": {ext: sum(1 for e in entries if e["ext"] == ext)
                         for ext in sorted({e["ext"] for e in entries})},
              "by_project": {p: sum(1 for e in entries if e["project"] == p)
                             for p in sorted({e["project"] for e in entries})},
              "duplicate_groups": duplicate_groups, "version_chains": chains, "entries": entries}
    canonical = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    result["index_sha256"] = hashlib.sha256(canonical).hexdigest()
    _emit(result, output)
    return 0


def cmd_search(index_path, query=None, where=None, sha_prefix=None):
    try:
        with open(index_path, encoding="utf-8") as fh:
            index = json.load(fh)
        entries = index.get("entries")
        if not isinstance(entries, list):
            raise ValueError("索引缺 entries")
    except (OSError, ValueError) as exc:
        _emit({"ok": False, "error": "索引无法读取；先用 index 命令生成", "detail": str(exc)})
        return 2
    hits = list(entries)
    if sha_prefix:
        prefix = sha_prefix.lower()
        if not re.fullmatch(r"[0-9a-f]{8,64}", prefix):
            _emit({"ok": False, "error": "sha 前缀必须是 8-64 位十六进制，防止模糊匹配冒充定位"})
            return 2
        hits = [e for e in hits if str(e.get("sha256", "")).startswith(prefix)]
    for clause in where or []:
        if "=" not in clause:
            _emit({"ok": False, "error": "--where 需要 field=value 形式", "clause": clause})
            return 2
        field, value = clause.split("=", 1)
        hits = [e for e in hits if str(e.get(field.strip(), "")) == value.strip()]
    if query:
        terms = [t.lower() for t in re.split(r"\s+", query.strip()) if t]
        for term in terms:
            hits = [e for e in hits
                    if any(term in token for token in e.get("tokens", [])) or term in e.get("path", "").lower()]
    hits = hits[:100]
    _emit({"ok": True, "hits": hits, "hit_count": len(hits), "no_match": not hits,
           "query": query, "where": where or [], "sha_prefix": sha_prefix,
           "status": "no_match" if not hits else "pass",
           "note": "无命中如实报告 no_match；命中均附 path/sha256/source_locator 出处"})
    return 0


def _result_metrics(data, label):
    manifest = data.get("manifest", []) if isinstance(data, dict) else []
    manifest = [row for row in manifest if isinstance(row, dict)]
    filled_cells = 0
    rows_missing = 0
    for row in manifest:
        missing = [f for f in MANIFEST_REQUIRED
                   if not str(row.get(f, "")).strip() or str(row.get(f, "")).strip() == "unknown"]
        filled_cells += len(MANIFEST_REQUIRED) - len(missing)
        if missing:
            rows_missing += 1
    total_cells = len(manifest) * len(MANIFEST_REQUIRED)
    recovery = data.get("recovery", []) if isinstance(data, dict) else []
    unresolved = sum(1 for r in recovery
                     if isinstance(r, dict) and r.get("status") in ("open", "blocked"))
    return {"label": label, "files_listed": len(manifest),
            "fill_rate": (filled_cells / total_cells) if total_cells else None,
            "rows_with_missing_required": rows_missing,
            "dedup_groups": len((data.get("dedup") or {}).get("groups", [])) if isinstance(data, dict) else 0,
            "version_chains": len(data.get("versions", {})) if isinstance(data, dict) else 0,
            "unresolved_recovery": unresolved}


def cmd_gain(baseline_path, skill_path, output=None):
    try:
        with open(baseline_path, encoding="utf-8") as fh:
            baseline = json.load(fh)
        with open(skill_path, encoding="utf-8") as fh:
            skill = json.load(fh)
    except (OSError, ValueError) as exc:
        _emit({"ok": False, "error": "对照结果无法读取", "detail": str(exc)})
        return 2
    base_case, skill_case = baseline.get("case_id"), skill.get("case_id")
    base_input = (baseline.get("run") or {}).get("input_inventory_sha256")
    skill_input = (skill.get("run") or {}).get("input_inventory_sha256")
    if not base_case or base_case != skill_case:
        _emit({"ok": False, "error": "case_id 不一致，不是同一案例的同输入对照，拒绝计算增益",
               "baseline_case_id": base_case, "skill_case_id": skill_case})
        return 1
    if not base_input or base_input != skill_input:
        _emit({"ok": False, "error": "input_inventory_sha256 不一致，输入批次不同，拒绝计算增益",
               "recovery": "对同一原始批次分别跑基础与 Skill 两组，再执行本命令"})
        return 1
    base_m = _result_metrics(baseline, "baseline")
    skill_m = _result_metrics(skill, "skill")
    delta = {"fill_rate": None, "files_listed": skill_m["files_listed"] - base_m["files_listed"],
             "rows_with_missing_required": base_m["rows_with_missing_required"] - skill_m["rows_with_missing_required"],
             "unresolved_recovery": base_m["unresolved_recovery"] - skill_m["unresolved_recovery"]}
    if base_m["fill_rate"] is not None and skill_m["fill_rate"] is not None:
        delta["fill_rate"] = skill_m["fill_rate"] - base_m["fill_rate"]
    result = {"ok": True, "method": "same_case_same_input_replay",
              "case_id": base_case, "input_inventory_sha256": base_input,
              "baseline": base_m, "skill": skill_m, "delta": delta,
              "manual_edits_saved": max(0, delta["rows_with_missing_required"]),
              "computed_with": "python3 scripts/file_tool.py gain --baseline %s --skill %s"
                               % (baseline_path, skill_path),
              "note": "指标全部由双方 manifest 实算；不同 case 或不同输入批次一律拒绝，防止编造提升"}
    _emit(result, output)
    return 0



def cmd_schema(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        _emit({"ok": False, "errors": ["result.json 无法读取或解析: %s" % exc]})
        return 2
    if not isinstance(data, dict):
        _emit({"ok": False, "errors": ["顶层必须是对象"]})
        return 1
    errors = []
    for key in ("case_id", "status", "directory_tree", "manifest", "dedup", "versions",
                "operations", "recovery", "run", "gain", "unchecked", "sources", "uncertainty", "change_log"):
        if key not in data:
            errors.append("缺顶层字段 %s" % key)
    if data.get("status") not in {"pass", "issues", "partial", "failed"}:
        errors.append("status 非法")
    manifest = data.get("manifest", [])
    if not isinstance(manifest, list):
        errors.append("manifest 必须是数组")
        manifest = []
    paths = set()
    for index, row in enumerate(manifest):
        if not isinstance(row, dict):
            errors.append("manifest[%d] 必须是对象" % index)
            continue
        for key in MANIFEST_REQUIRED:
            if key not in row or row[key] in (None, ""):
                errors.append("manifest[%d] 缺或空 %s" % (index, key))
        if not SHA256_RE.fullmatch(str(row.get("sha256", "")).lower()):
            errors.append("manifest[%d] sha256 必须为 64 位小写十六进制" % index)
        if not _safe_rel(row.get("path")):
            errors.append("manifest[%d] path 必须是安全的根内相对路径" % index)
        elif row["path"] in paths:
            errors.append("manifest[%d] path 重复" % index)
        else:
            paths.add(row["path"])
    operations = data.get("operations", [])
    if not isinstance(operations, list):
        errors.append("operations 必须是数组")
        operations = []
    for index, row in enumerate(operations):
        if not isinstance(row, dict):
            errors.append("operations[%d] 必须是对象" % index)
            continue
        for key in ("action", "src", "dst", "result", "operator", "timestamp"):
            if key not in row:
                errors.append("operations[%d] 缺 %s" % (index, key))
    recovery = data.get("recovery", [])
    if not isinstance(recovery, list):
        errors.append("recovery 必须是数组")
        recovery = []
    for index, row in enumerate(recovery):
        if not isinstance(row, dict):
            errors.append("recovery[%d] 必须是对象" % index)
            continue
        for key in ("type", "path", "status", "action", "recovery"):
            if key not in row:
                errors.append("recovery[%d] 缺 %s" % (index, key))
        if row.get("status") not in {"resolved", "open", "blocked"}:
            errors.append("recovery[%d] status 非法" % index)
        if data.get("status") == "pass" and row.get("status") != "resolved":
            errors.append("status=pass 但 recovery[%d] 未解决" % index)
    run = data.get("run")
    if not isinstance(run, dict):
        errors.append("run 必须是对象")
    else:
        for key in ("tool_version", "commands", "input_root", "input_inventory_sha256", "started_at", "completed_at"):
            if key not in run or run[key] in (None, "", []):
                errors.append("run 缺或空 %s" % key)
        if not SHA256_RE.fullmatch(str(run.get("input_inventory_sha256", "")).lower()):
            errors.append("run.input_inventory_sha256 必须是完整 sha256")
    versions = data.get("versions", {})
    if not isinstance(versions, dict):
        errors.append("versions 必须是对象")
    else:
        for base, chain in versions.items():
            if not isinstance(chain, dict):
                errors.append("versions[%s] 必须是对象" % base)
                continue
            for key in ("current", "history", "basis"):
                if key not in chain:
                    errors.append("versions[%s] 缺 %s" % (base, key))
            history = chain.get("history")
            if not isinstance(history, list):
                errors.append("versions[%s].history 必须是数组" % base)
            elif chain.get("current") in history:
                errors.append("versions[%s] current 不能同时在 history" % base)
    dedup = data.get("dedup", {})
    if not isinstance(dedup, dict) or not isinstance(dedup.get("groups"), list):
        errors.append("dedup.groups 必须是数组")
    else:
        for index, group in enumerate(dedup["groups"]):
            if not isinstance(group, dict) or not SHA256_RE.fullmatch(str(group.get("sha256", "")).lower()):
                errors.append("dedup.groups[%d] 缺完整 sha256" % index)
            if not isinstance(group, dict) or not isinstance(group.get("files"), list) or len(group["files"]) < 2:
                errors.append("dedup.groups[%d].files 至少两个路径" % index)
            elif group.get("keep") not in group["files"]:
                errors.append("dedup.groups[%d].keep 必须属于 files" % index)
    unchecked = data.get("unchecked", [])
    if not isinstance(unchecked, list):
        errors.append("unchecked 必须是数组")
    elif data.get("status") == "pass" and unchecked:
        errors.append("status=pass 但 unchecked 非空；未核对的文件必须降级为 issues/partial")
    gain = data.get("gain")
    if not isinstance(gain, dict):
        errors.append("gain 必须是对象")
    else:
        for key in ("baseline_fill_rate", "skill_fill_rate", "manual_edits_saved"):
            if key not in gain:
                errors.append("gain 缺字段 %s" % key)
        measured = [gain.get(key) for key in ("baseline_fill_rate", "skill_fill_rate", "manual_edits_saved")
                    if gain.get(key) is not None]
        if measured:
            if len(measured) < 2 or gain.get("baseline_fill_rate") is None or gain.get("skill_fill_rate") is None:
                errors.append("gain 只填单侧数值；增益必须同输入双侧对照")
            if not str(gain.get("computed_with", "")).strip():
                errors.append("gain 填了数值但缺 computed_with 计算命令，无法复核")
            gain_input = str(gain.get("input_inventory_sha256", "")).lower()
            run_input = str((data.get("run") or {}).get("input_inventory_sha256", "")).lower()
            if gain_input != run_input or not SHA256_RE.fullmatch(gain_input):
                errors.append("gain.input_inventory_sha256 必须等于 run.input_inventory_sha256，证明同输入")
    if errors:
        _emit({"ok": False, "errors": errors})
        return 1
    _emit({"ok": True, "manifest": len(manifest), "operations": len(operations),
           "recovery": len(recovery), "tool_version": run["tool_version"]})
    return 0


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    command, args = argv[0], argv[1:]
    try:
        if command == "inventory" and len(args) >= 1:
            output = args[args.index("--output") + 1] if "--output" in args else None
            return cmd_inventory(args[0], output)
        if command == "checkmap" and len(args) >= 3 and "--spec" in args:
            return cmd_checkmap(args[0], args[args.index("--spec") + 1])
        if command == "mapmeta" and "--map" in args and "--output" in args and args:
            return cmd_mapmeta(args[0], args[args.index("--map") + 1], args[args.index("--output") + 1])
        if command == "diff" and len(args) >= 2:
            return cmd_diff(args[0], args[1],
                            args[args.index("--old-version") + 1] if "--old-version" in args else None,
                            args[args.index("--new-version") + 1] if "--new-version" in args else None)
        if command == "verify" and len(args) >= 3 and "--manifest" in args:
            source_root = args[args.index("--source-root") + 1] if "--source-root" in args else None
            return cmd_verify(args[0], args[args.index("--manifest") + 1], source_root)
        if command == "archive" and len(args) >= 5 and "--manifest" in args and "--output" in args:
            return cmd_archive(args[0], args[args.index("--manifest") + 1],
                               args[args.index("--output") + 1], "--force" in args)
        if command == "schema" and len(args) == 1:
            return cmd_schema(args[0])
        if command == "ingest" and len(args) >= 7 and "--library" in args and "--plan" in args and "--log" in args:
            return cmd_ingest(args[0], args[args.index("--library") + 1],
                              args[args.index("--plan") + 1], args[args.index("--log") + 1],
                              "--resume" in args)
        if command == "extract" and len(args) >= 3 and "--output" in args:
            return cmd_extract(args[0], args[args.index("--output") + 1],
                               args[args.index("--log") + 1] if "--log" in args else None)
        if command == "clean" and len(args) >= 1:
            return cmd_clean(args[0], "--apply" in args)
        if command == "index" and len(args) >= 3 and "--output" in args:
            return cmd_index(args[0], args[args.index("--output") + 1])
        if command == "search" and len(args) >= 1:
            wheres = [args[i + 1] for i, a in enumerate(args) if a == "--where" and i + 1 < len(args)]
            return cmd_search(args[0],
                              args[args.index("--query") + 1] if "--query" in args else None,
                              wheres or None,
                              args[args.index("--sha") + 1] if "--sha" in args else None)
        if command == "gain" and "--baseline" in args and "--skill" in args:
            return cmd_gain(args[args.index("--baseline") + 1], args[args.index("--skill") + 1],
                            args[args.index("--output") + 1] if "--output" in args else None)
    except (IndexError, OSError, ValueError) as exc:
        _emit({"ok": False, "error": "参数或运行错误", "detail": str(exc)})
        return 2
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
