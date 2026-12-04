#!/usr/bin/env python3
"""合成变异 bench：正常批次零误杀；每种关键损坏/缺字段变异必须命中。"""
import csv
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(os.path.join(HERE, "..", "scripts", "file_tool.py"))
TMP = tempfile.mkdtemp(prefix="file-tool-bench-")
checks = []


def put(path, text="", binary=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if binary:
        with open(path, "wb") as fh:
            fh.write(text)
    else:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    return path


def dump(path, data):
    return put(path, json.dumps(data, ensure_ascii=False, indent=2))


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def run(*args, env=None):
    merged_env = dict(os.environ)
    if env:
        merged_env.update(env)
    proc = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=merged_env)
    try:
        return proc.returncode, json.loads(proc.stdout)
    except Exception:
        return proc.returncode, {"raw": proc.stdout[:500], "stderr": proc.stderr[:500]}


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


# inventory：同内容不误报版本，不同内容才形成候选版本链。
BATCH = os.path.join(TMP, "batch")
put(os.path.join(BATCH, "report_v1.pdf"), "AAA")
put(os.path.join(BATCH, "report_v2.pdf"), "BBBB")
put(os.path.join(BATCH, "report_final.pdf"), "CCCCC")
put(os.path.join(BATCH, "a.txt"), "same-content")
put(os.path.join(BATCH, "a_copy.txt"), "same-content")
put(os.path.join(BATCH, "empty.txt"))
put(os.path.join(BATCH, "data", "raw.csv"), "x,y\n1,2\n")
rc, inv = run("inventory", BATCH)
add("inventory正向:文件数/权限/完整哈希", rc == 0 and inv.get("n_files") == 7
    and all(len(row["sha256"]) == 64 and row.get("permissions") for row in inv.get("files", [])),
    str(inv)[:300])
add("inventory正向:内容重复组", len(inv.get("duplicate_groups", [])) == 1
    and inv["duplicate_groups"][0]["files"] == ["a.txt", "a_copy.txt"]
    and len(inv["duplicate_groups"][0]["sha256"]) == 64, str(inv.get("duplicate_groups"))[:200])
add("inventory正向:内容不同才报版本", len(inv.get("version_chains", [])) == 1
    and inv["version_chains"][0]["base"] == "report"
    and len(inv["version_chains"][0]["files"]) == 3, str(inv.get("version_chains"))[:250])
add("inventory正向:空文件与复跑指纹", inv.get("empty_files") == ["empty.txt"]
    and len(inv.get("inventory_sha256", "")) == 64, str(inv.get("inventory_sha256")))
link_path = os.path.join(BATCH, "alias.txt")
os.symlink(os.path.join(BATCH, "a.txt"), link_path)
rc, linked = run("inventory", BATCH)
add("inventory变异:软链异常必命中且非零退出", rc == 1 and any(a["issue"] == "file_symlink"
    for a in linked.get("anomalies", [])), str(linked)[:250])
os.unlink(link_path)

SPEC = dump(os.path.join(TMP, "spec.json"),
            {"path_patterns": ["data/.+", "[^/]+"], "required_meta": []})
rc, check = run("checkmap", BATCH, "--spec", SPEC)
add("checkmap正向:规范内零误报", rc == 0 and check.get("ok"), str(check)[:250])
put(os.path.join(BATCH, "misc", "x.bin"), "z")
rc, check = run("checkmap", BATCH, "--spec", SPEC)
add("checkmap变异:路径违规必命中", rc == 1 and "misc/x.bin" in check.get("path_violations", []),
    str(check)[:200])

# mapmeta：列映射、常量、逐字段出处、缺字段/显式 unknown。
source_csv = os.path.join(TMP, "input.csv")
with open(source_csv, "w", encoding="utf-8", newline="") as fh:
    writer = csv.DictWriter(fh, fieldnames=["原路径", "哈希", "字节", "来源", "定位", "版本", "日期", "权限"])
    writer.writeheader()
    writer.writerow({"原路径": "data/raw.csv", "哈希": "a" * 64, "字节": 8, "来源": "仪器A",
                     "定位": "upload/batch-1/data/raw.csv", "版本": "v1", "日期": "2026-01-02", "权限": "0644"})
map_path = dump(os.path.join(TMP, "map.json"), {
    "mapping_version": "map-1.0",
    "column_map": {"path": "原路径", "sha256": "哈希", "size": "字节", "source": "来源",
                   "source_locator": "定位", "version": "版本", "collected_at": "日期", "permissions": "权限"},
    "constants": {"project": "P1"}, "required": ["path", "sha256", "size", "source", "source_locator",
                                                "version", "collected_at", "project", "permissions"]})
manifest_csv = os.path.join(TMP, "mapped.csv")
rc, mapped = run("mapmeta", source_csv, "--map", map_path, "--output", manifest_csv)
with open(manifest_csv, encoding="utf-8-sig", newline="") as fh:
    mapped_rows = list(csv.DictReader(fh))
provenance = json.loads(mapped_rows[0]["field_provenance"])
add("mapmeta正向:批量映射与字段出处", rc == 0 and mapped.get("ok") and mapped_rows[0]["project"] == "P1"
    and provenance["path"]["column"] == "原路径" and provenance["project"]["kind"] == "constant"
    and mapped_rows[0]["mapping_version"] == "map-1.0", str(mapped)[:250])
with open(source_csv, "a", encoding="utf-8", newline="") as fh:
    fh.write("data/missing.csv,b*64,1,,upload/missing,v1,2026-01-02,0644\n".replace("b*64", "b" * 64))
rc, missing = run("mapmeta", source_csv, "--map", map_path, "--output", manifest_csv)
add("mapmeta变异:必填来源缺失必命中", rc == 1 and any(a["issue"] == "required_metadata_missing"
    and a["field"] == "source" for a in missing.get("anomalies", [])), str(missing)[:250])
unknown_map = dump(os.path.join(TMP, "map-unknown.json"), {**json.load(open(map_path, encoding="utf-8")),
                                                            "allow_unknown": ["source"]})
rc, unknown = run("mapmeta", source_csv, "--map", unknown_map, "--output", manifest_csv)
add("mapmeta异常:unknown诚实降级不误杀", rc == 0 and unknown.get("status") == "issues"
    and any(a["issue"] == "metadata_unknown" for a in unknown.get("anomalies", [])), str(unknown)[:250])

# diff：相同内容零差异，文本变化给坐标，二进制不伪造逐行差异。
old = put(os.path.join(TMP, "old.txt"), "alpha\nbeta\n")
new = put(os.path.join(TMP, "new.txt"), "alpha\ngamma\ndelta\n")
same = put(os.path.join(TMP, "same.txt"), "alpha\nbeta\n")
rc, diff = run("diff", old, same, "--old-version", "v1", "--new-version", "v1-copy")
add("diff正向:同内容不误报版本差异", rc == 0 and diff.get("identical") and diff.get("relation") == "duplicate"
    and diff.get("diff_lines") == [], str(diff)[:200])
rc, diff = run("diff", old, new, "--old-version", "v1", "--new-version", "v2")
add("diff变异:文本变化必命中", rc == 0 and not diff.get("identical") and diff.get("added_lines") == 2
    and diff.get("deleted_lines") == 1 and any("-beta" in line for line in diff.get("diff_lines", [])),
    str(diff)[:300])
binary_old = put(os.path.join(TMP, "old.bin"), b"\x00\xff\x01", binary=True)
binary_new = put(os.path.join(TMP, "new.bin"), b"\x00\xff\x02", binary=True)
rc, diff = run("diff", binary_old, binary_new)
add("diff变异:二进制变化必命中不伪造文本", rc == 0 and diff.get("kind") == "binary_or_non_utf8"
    and not diff.get("identical"), str(diff)[:200])

# verify + archive：路径、权限、来源、未登记、版本关系与损坏恢复。
LIB = os.path.join(TMP, "library")
lib_files = {"data/a.txt": "alpha\n", "docs/v1.txt": "old\n", "docs/v2.txt": "new\n"}
manifest = []
for rel, content in lib_files.items():
    path = put(os.path.join(LIB, *rel.split("/")), content)
    manifest.append({"path": rel, "sha256": sha(path), "size": os.path.getsize(path),
                     "source": "synthetic-bench", "source_locator": "memory://bench/" + rel,
                     "version": "v1" if rel != "docs/v2.txt" else "v2",
                     "collected_at": "2026-01-02", "project": "P1",
                     "permissions": "%04o" % stat.S_IMODE(os.stat(path).st_mode)})
manifest[2]["supersedes"] = "docs/v1.txt"
manifest_json = dump(os.path.join(TMP, "manifest.json"), {"manifest": manifest})
rc, verified = run("verify", LIB, "--manifest", manifest_json)
add("verify正向:哈希/权限/来源/版本零误杀", rc == 0 and verified.get("ok")
    and verified.get("checked_files") == 3, str(verified)[:400])
put(os.path.join(LIB, "data", "a.txt"), "CORRUPTED\n")
rc, corrupted = run("verify", LIB, "--manifest", manifest_json)
add("verify变异:文件损坏哈希不符必命中", rc == 1 and corrupted.get("hash_mismatches")
    and corrupted["hash_mismatches"][0]["status"] == "corrupt"
    and corrupted["hash_mismatches"][0]["actual_sha256"] == sha(os.path.join(LIB, "data", "a.txt")),
    str(corrupted)[:400])
put(os.path.join(LIB, "data", "a.txt"), lib_files["data/a.txt"])
os.chmod(os.path.join(LIB, "data", "a.txt"), 0o600)
rc, permission = run("verify", LIB, "--manifest", manifest_json)
add("verify变异:权限不符必命中", rc == 1 and permission.get("permission_mismatches"), str(permission)[:300])
os.chmod(os.path.join(LIB, "data", "a.txt"), int(manifest[0]["permissions"], 8))
put(os.path.join(LIB, "data", "unlisted.txt"), "new")
rc, unlisted = run("verify", LIB, "--manifest", manifest_json)
add("verify变异:未登记文件必命中", rc == 1 and unlisted.get("unlisted_files") == ["data/unlisted.txt"],
    str(unlisted)[:250])
os.unlink(os.path.join(LIB, "data", "unlisted.txt"))
bad_version = json.loads(json.dumps(manifest))
bad_version[0]["supersedes"] = "docs/v1.txt"
bad_version[0]["sha256"] = bad_version[1]["sha256"]
bad_version_path = dump(os.path.join(TMP, "bad-version.json"), bad_version)
rc, version_bad = run("verify", LIB, "--manifest", bad_version_path)
add("verify变异:把相同内容写成替代版本必命中", rc == 1 and any(e["issue"] == "supersedes_identical_content"
    for e in version_bad.get("version_errors", [])), str(version_bad)[:350])

archive_path = os.path.join(TMP, "handoff.zip")
rc, archived = run("archive", LIB, "--manifest", manifest_json, "--output", archive_path)
with zipfile.ZipFile(archive_path) as zf:
    archive_names = zf.namelist()
    archive_crc = zf.testzip()
add("archive正向:清单入包/CRC/包哈希", rc == 0 and archived.get("ok") and archived.get("crc_verified")
    and archive_crc is None and len(archived.get("archive_sha256", "")) == 64
    and "archive_manifest.json" in archive_names and "library/data/a.txt" in archive_names,
    str(archived)[:300])
rc, overwrite = run("archive", LIB, "--manifest", manifest_json, "--output", archive_path)
add("archive变异:重名归档不静默覆盖", rc == 1 and not overwrite.get("ok")
    and "--force" in overwrite.get("error", ""), str(overwrite)[:200])
put(os.path.join(LIB, "docs", "v2.txt"), "CORRUPTED AFTER VERIFY\n")
partial_archive = os.path.join(TMP, "must-not-exist.zip")
rc, refused = run("archive", LIB, "--manifest", manifest_json, "--output", partial_archive)
add("archive变异:损坏文件拒绝归档且无半截包", rc == 1 and not os.path.exists(partial_archive)
    and "verify" in refused.get("error", ""), str(refused)[:250])
put(os.path.join(LIB, "docs", "v2.txt"), lib_files["docs/v2.txt"])

# schema：可核验版本字段、完整 sha、运行复跑记录、恢复闭环。
BASE = {
    "case_id": "c1", "status": "pass", "directory_tree": {"data": ["a.txt"]},
    "manifest": [dict(manifest[0])],
    "dedup": {"groups": [{"sha256": "c" * 64, "files": ["a.txt", "a_copy.txt"], "keep": "a.txt"}],
              "freed_bytes": 4},
    "versions": {"docs": {"current": "docs/v2.txt", "history": ["docs/v1.txt"],
                           "basis": ["distinct_sha256", "mtime_ns"]}},
    "operations": [{"action": "move", "src": "upload/a.txt", "dst": "data/a.txt", "result": "ok",
                    "operator": "agent", "timestamp": "2026-01-02T03:04:05Z"}],
    "recovery": [{"type": "hash_mismatch", "path": "data/a.txt", "status": "resolved",
                  "action": "保留原件并重新采集", "recovery": "重跑 verify 通过"}],
    "run": {"tool_version": "2.1.0", "commands": ["inventory batch/", "verify library/ --manifest manifest.json"],
            "input_root": "batch/", "input_inventory_sha256": "d" * 64,
            "started_at": "2026-01-02T03:00:00Z", "completed_at": "2026-01-02T03:05:00Z"},
    "gain": {"baseline_fill_rate": 0.6, "skill_fill_rate": 0.98, "manual_edits_saved": 3,
             "input_inventory_sha256": "d" * 64,
             "computed_with": "python3 scripts/file_tool.py gain --baseline base.json --skill skill.json"},
    "unchecked": [], "sources": ["upload/batch-1"], "uncertainty": [], "change_log": ["v1 -> v2"]}
base_path = dump(os.path.join(TMP, "result.json"), BASE)
rc, schema = run("schema", base_path)
add("schema正向:可核验交付零误杀", rc == 0 and schema.get("ok"), str(schema)[:400])

for name, mutate, expected in [
    ("manifest缺完整sha256", lambda x: x["manifest"][0].update(sha256="abc"), "sha256"),
    ("缺权限字段", lambda x: x["manifest"][0].pop("permissions"), "permissions"),
    ("缺来源定位", lambda x: x["manifest"][0].pop("source_locator"), "source_locator"),
    ("操作缺时间", lambda x: x["operations"][0].pop("timestamp"), "timestamp"),
    ("缺run复跑记录", lambda x: x.pop("run"), "run"),
    ("pass但异常未恢复", lambda x: x["recovery"][0].update(status="open"), "recovery"),
    ("current误入history", lambda x: x["versions"]["docs"]["history"].append("docs/v2.txt"), "current"),
    ("gain只填单侧", lambda x: x["gain"].update(baseline_fill_rate=None), "gain"),
    ("gain缺计算命令", lambda x: x["gain"].pop("computed_with"), "computed_with"),
    ("gain输入指纹不符", lambda x: x["gain"].update(input_inventory_sha256="e" * 64), "同输入"),
    ("pass但unchecked非空", lambda x: x.update(unchecked=["data/a.txt"]), "unchecked"),
]:
    bad = json.loads(json.dumps(BASE))
    mutate(bad)
    path = dump(os.path.join(TMP, "bad-" + str(len(checks)) + ".json"), bad)
    rc, result = run("schema", path)
    add("schema变异:" + name + "必命中", rc == 1 and any(expected in error for error in result.get("errors", [])),
        str(result)[:250])

# verify --source-root：来源定位必须回链到真实源文件，内容不一致必命中。
SRC = os.path.join(TMP, "upload", "batch-1")
put(os.path.join(SRC, "raw", "sample.dat"), "raw-bytes")
put(os.path.join(SRC, "notes.txt"), "notes")
lib2 = os.path.join(TMP, "library2")
lib2_files = {"data/sample.dat": "raw-bytes", "docs/notes.txt": "notes"}
manifest2 = []
for rel, content in lib2_files.items():
    path = put(os.path.join(lib2, *rel.split("/")), content)
    manifest2.append({"path": rel, "sha256": sha(path), "size": os.path.getsize(path),
                      "source": "synthetic-bench",
                      "source_locator": ("raw/sample.dat" if "sample" in rel else "notes.txt"),
                      "version": "unversioned", "collected_at": "2026-01-02", "project": "P1",
                      "permissions": "%04o" % stat.S_IMODE(os.stat(path).st_mode)})
manifest2_path = dump(os.path.join(TMP, "manifest2.json"), {"manifest": manifest2})
rc, linked = run("verify", lib2, "--manifest", manifest2_path, "--source-root", SRC)
add("verify正向:source_locator回链源文件零误杀", rc == 0 and linked.get("ok")
    and linked.get("source_checked_files") == 2, str(linked)[:300])
put(os.path.join(SRC, "notes.txt"), "TAMPERED")
rc, src_bad = run("verify", lib2, "--manifest", manifest2_path, "--source-root", SRC)
add("verify变异:来源文件被改必命中", rc == 1 and any(e.get("issue") == "source_locator_content_mismatch"
    for e in src_bad.get("locator_errors", [])), str(src_bad)[:300])
put(os.path.join(SRC, "notes.txt"), "notes")
os.unlink(os.path.join(SRC, "raw", "sample.dat"))
rc, src_gone = run("verify", lib2, "--manifest", manifest2_path, "--source-root", SRC)
add("verify变异:来源文件缺失必命中", rc == 1 and any(e.get("issue") == "source_locator_missing_file"
    for e in src_gone.get("locator_errors", [])), str(src_gone)[:250])
put(os.path.join(SRC, "raw", "sample.dat"), "raw-bytes")
bad_dup = json.loads(json.dumps(manifest2))
bad_dup.append(dict(bad_dup[1], path="docs/notes-copy.txt", duplicate_of="docs/notes.txt",
                    sha256="f" * 64))
bad_dup_path = dump(os.path.join(TMP, "bad-dup.json"), {"manifest": bad_dup})
rc, dup_bad = run("verify", lib2, "--manifest", bad_dup_path)
add("verify变异:duplicate_of指向不同内容必命中", rc == 1 and any(e.get("issue") == "duplicate_of_content_differs"
    for e in dup_bad.get("duplicate_errors", [])), str(dup_bad)[:300])

# ingest：按计划批量入库，哈希核验、断点续传、冲突与空间闸。
BATCH2 = os.path.join(TMP, "upload2")
put(os.path.join(BATCH2, "数据 甲.csv"), "a1")
put(os.path.join(BATCH2, "子 目录", "报告 (终稿).txt"), "a22")
put(os.path.join(BATCH2, "big.bin"), "a" * 2048, binary=False)
LIB3 = os.path.join(TMP, "library3")
plan_path = dump(os.path.join(TMP, "plan.json"), {"plan": [
    {"src": "数据 甲.csv", "dst": "2026/原始数据/数据 甲.csv"},
    {"src": "子 目录/报告 (终稿).txt", "dst": "2026/文档/报告 (终稿).txt"},
    {"src": "big.bin", "dst": "2026/原始数据/big.bin"}]})
log_path = os.path.join(TMP, "ingest-log.json")
rc, ing = run("ingest", BATCH2, "--library", LIB3, "--plan", plan_path, "--log", log_path)
with open(log_path, encoding="utf-8") as fh:
    ingest_entries = json.load(fh)["entries"]
ok_copy = (rc == 0 and ing.get("copied") == 3 and ing.get("failed_or_blocked") == []
           and all(sha(os.path.join(LIB3, *e["dst"].split("/"))) == e["sha256"]
                   for e in ingest_entries))
add("ingest正向:特殊字符批量入库且哈希一致", ok_copy and ing.get("status") == "pass", str(ing)[:300])
rc, ing2 = run("ingest", BATCH2, "--library", LIB3, "--plan", plan_path, "--log", log_path, "--resume")
add("ingest正向:断点续传不重复写入", rc == 0 and ing2.get("resumed") + ing2.get("reused") == 3
    and ing2.get("copied") == 0, str(ing2)[:250])
put(os.path.join(LIB3, "2026", "文档", "报告 (终稿).txt"), "DIFFERENT")
rc, conflict = run("ingest", BATCH2, "--library", LIB3, "--plan", plan_path, "--log", log_path)
add("ingest变异:重名不同内容整批中止不覆盖", rc == 1 and conflict.get("aborted")
    and any(f.get("issue") == "name_conflict_content_differs" for f in conflict.get("failed_or_blocked", []))
    and open(os.path.join(LIB3, "2026", "文档", "报告 (终稿).txt"), encoding="utf-8").read() == "DIFFERENT",
    str(conflict)[:300])
put(os.path.join(LIB3, "2026", "文档", "报告 (终稿).txt"), "a22")
bad_plan = dump(os.path.join(TMP, "bad-plan.json"), {"plan": [
    {"src": "数据 甲.csv", "dst": "../escape.txt"}]})
rc, unsafe = run("ingest", BATCH2, "--library", LIB3, "--plan", bad_plan, "--log", log_path)
add("ingest变异:目标路径穿越必命中", rc == 1 and unsafe.get("aborted")
    and any(f.get("issue") == "unsafe_target_path" for f in unsafe.get("failed_or_blocked", []))
    and not os.path.exists(os.path.join(TMP, "escape.txt")), str(unsafe)[:250])
partial_plan = dump(os.path.join(TMP, "partial-plan.json"), {"plan": [
    {"src": "数据 甲.csv", "dst": "2026/甲.csv"}, {"src": "不存在.txt", "dst": "2026/缺.txt"}]})
LIB4 = os.path.join(TMP, "library4")
rc, part = run("ingest", BATCH2, "--library", LIB4, "--plan", partial_plan, "--log", log_path)
add("ingest异常:缺件blocked其余照做且状态partial", rc == 1 and part.get("status") == "partial"
    and part.get("copied") == 1 and any(b.get("issue") == "source_missing_or_symlink"
    for b in part.get("blocked", [])), str(part)[:300])
LIB5 = os.path.join(TMP, "library5")
rc, space = run("ingest", BATCH2, "--library", LIB5, "--plan", plan_path, "--log", log_path,
                env={"FILE_TOOL_MIN_FREE_BYTES": str(10**15)})
add("ingest变异:空间不足整体拒绝", rc == 1 and "存储空间不足" in space.get("error", "")
    and not os.path.exists(LIB5), str(space)[:250])

# extract：压缩包安全展开；路径穿越/损坏包/异内容覆盖必命中。
zip_path = os.path.join(TMP, "batch.zip")
with zipfile.ZipFile(zip_path, "w") as zf:
    zf.writestr("实验记录.csv", "x,y\n")
    zf.writestr("子目录/说明.txt", "readme")
EXTRACTED = os.path.join(TMP, "extracted")
rc, ext = run("extract", zip_path, "--output", EXTRACTED, "--log", os.path.join(TMP, "extract-log.json"))
add("extract正向:中文名展开并记录哈希", rc == 0 and ext.get("extracted") == 2
    and os.path.isfile(os.path.join(EXTRACTED, "实验记录.csv"))
    and all(len(e["sha256"]) == 64 for e in ext.get("entries", [])), str(ext)[:250])
evil_zip = os.path.join(TMP, "evil.zip")
with zipfile.ZipFile(evil_zip, "w") as zf:
    zf.writestr("../evil.txt", "x")
    zf.writestr("ok.txt", "y")
rc, evil = run("extract", evil_zip, "--output", os.path.join(TMP, "extracted2"))
add("extract变异:路径穿越条目必命中", rc == 1 and any(f.get("issue") == "zip_unsafe_path"
    for f in evil.get("failures", [])) and not os.path.exists(os.path.join(TMP, "evil.txt")), str(evil)[:250])
broken_zip = os.path.join(TMP, "broken.zip")
payload = b"hello world hello world"
with zipfile.ZipFile(broken_zip, "w", compression=zipfile.ZIP_STORED) as zf:
    zf.writestr("a.txt", payload)
raw = bytearray(open(broken_zip, "rb").read())
at = raw.find(payload)  # 精确污染存储内容字节，testzip 必判 CRC 失败
raw[at + 1] ^= 0xFF
open(broken_zip, "wb").write(bytes(raw))
rc, broken = run("extract", broken_zip, "--output", os.path.join(TMP, "extracted3"))
add("extract变异:损坏包拒绝展开", rc != 0 and not broken.get("ok")
    and not os.path.isdir(os.path.join(TMP, "extracted3")), str(broken)[:200])
put(os.path.join(EXTRACTED, "实验记录.csv"), "OTHER CONTENT")
rc, exconflict = run("extract", zip_path, "--output", EXTRACTED)
add("extract变异:异内容重名不覆盖", rc == 1 and any(f.get("issue") == "extract_conflict_content_differs"
    for f in exconflict.get("failures", []))
    and open(os.path.join(EXTRACTED, "实验记录.csv"), encoding="utf-8").read() == "OTHER CONTENT",
    str(exconflict)[:250])

# clean：空目录只演练不删，--apply 只删空目录。
CLEAN = os.path.join(TMP, "cleanme")
os.makedirs(os.path.join(CLEAN, "empty1"))
os.makedirs(os.path.join(CLEAN, "parent", "empty2"))
put(os.path.join(CLEAN, "keep", "file.txt"), "keep")
rc, dry = run("clean", CLEAN)
add("clean正向:演练只列不删", rc == 0 and not dry.get("apply") and "empty1" in dry.get("empty_directories", [])
    and os.path.isdir(os.path.join(CLEAN, "empty1")), str(dry)[:250])
rc, applied = run("clean", CLEAN, "--apply")
add("clean变异:apply只删空目录不动文件", rc == 0 and applied.get("apply")
    and not os.path.exists(os.path.join(CLEAN, "empty1"))
    and not os.path.exists(os.path.join(CLEAN, "parent"))
    and os.path.isfile(os.path.join(CLEAN, "keep", "file.txt")), str(applied)[:250])

# index + search：索引实算填充率与版本链；检索命中带出处，无命中如实报。
index_path = os.path.join(TMP, "index.json")
rc, idx_head = run("index", manifest2_path, "--output", index_path)
with open(index_path, encoding="utf-8") as fh:
    idx = json.load(fh)
add("index正向:填充率/别名/版本链实算", rc == 0 and idx_head.get("ok") and idx.get("n_files") == 2
    and idx["field_fill"]["sha256"]["rate"] == 1.0
    and len(idx.get("index_sha256", "")) == 64, str(idx)[:300])
sparse = dump(os.path.join(TMP, "sparse.json"), {"manifest": [
    dict(manifest2[0], source=""), manifest2[1]]})
sparse_index = os.path.join(TMP, "index2.json")
rc, _ = run("index", sparse, "--output", sparse_index)
with open(sparse_index, encoding="utf-8") as fh:
    idx2 = json.load(fh)
add("index变异:字段缺失如实反映填充率", rc == 0 and idx2["field_fill"]["source"]["rate"] == 0.5, str(idx2)[:200])
rc, found = run("search", index_path, "--query", "sample")
add("search正向:命中带出处定位", rc == 0 and found.get("hit_count") == 1
    and found["hits"][0]["path"] == "data/sample.dat"
    and found["hits"][0].get("source_locator"), str(found)[:250])
rc, none = run("search", index_path, "--query", "不存在的东西")
add("search异常:无命中如实no_match不编造", rc == 0 and none.get("no_match")
    and none.get("hit_count") == 0 and none.get("status") == "no_match", str(none)[:200])
rc, byhash = run("search", index_path, "--sha", manifest2[0]["sha256"][:12])
add("search正向:sha前缀定位", rc == 0 and byhash.get("hit_count") == 1
    and byhash["hits"][0]["path"] == "data/sample.dat", str(byhash)[:200])

# gain：同 case 同输入才计算；不同输入/不同 case 一律拒绝。
def fake_result(case, fingerprint, rows):
    return {"case_id": case, "status": "pass", "manifest": rows,
            "dedup": {"groups": []}, "versions": {}, "recovery": [],
            "run": {"input_inventory_sha256": fingerprint}}
full_row = dict(manifest2[0])
sparse_row = {k: v for k, v in full_row.items() if k not in ("source", "project")}
gain_base = dump(os.path.join(TMP, "gain-base.json"),
                 fake_result("c1", "d" * 64, [sparse_row, sparse_row]))
gain_skill = dump(os.path.join(TMP, "gain-skill.json"),
                  fake_result("c1", "d" * 64, [full_row, full_row]))
gain_out = os.path.join(TMP, "gain.json")
rc, gain_head = run("gain", "--baseline", gain_base, "--skill", gain_skill, "--output", gain_out)
with open(gain_out, encoding="utf-8") as fh:
    gain = json.load(fh)
add("gain正向:同输入实算双侧填充率差", rc == 0 and gain.get("ok")
    and gain["delta"]["fill_rate"] is not None and gain["delta"]["fill_rate"] > 0
    and gain.get("manual_edits_saved") == 2 and "computed_with" in gain, str(gain)[:300])
gain_other = dump(os.path.join(TMP, "gain-other.json"),
                  fake_result("c1", "e" * 64, [full_row]))
rc, rejected = run("gain", "--baseline", gain_base, "--skill", gain_other)
add("gain变异:输入指纹不同拒绝计算", rc == 1 and "input_inventory_sha256" in rejected.get("error", ""),
    str(rejected)[:200])
gain_case = dump(os.path.join(TMP, "gain-case.json"),
                 fake_result("c2", "d" * 64, [full_row]))
rc, rejected2 = run("gain", "--baseline", gain_base, "--skill", gain_case)
add("gain变异:不同case拒绝计算", rc == 1 and "case_id" in rejected2.get("error", ""), str(rejected2)[:200])


ok = sum(1 for _, condition, _ in checks if condition)
for name, condition, detail in checks:
    print(("PASS" if condition else "FAIL"), name, ("| " + detail if not condition else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
