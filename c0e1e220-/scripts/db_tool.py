#!/usr/bin/env python3
"""SQLite 只读查询导出：保留 SQL、库版本、库/导出文件哈希与行数。仅标准库。

  query DB.sqlite --sql "SELECT ..." --out export.csv --log query_log.json

只接受单条 SELECT/WITH；以 mode=ro 打开数据库，写操作在驱动层也不可能成功。
失败给明确 error_code（DB_FILE_NOT_FOUND / NON_SELECT_QUERY /
DB_CONNECT_FAILED / DB_QUERY_FAILED），不猜字段、不补数值。空结果如实报 0 行。
"""
import csv
import datetime
import hashlib
import json
import os
import sqlite3
import sys
import urllib.request

TOOL_VERSION = "3.1.0"


def emit(obj, code=0):
    try:
        print(json.dumps(obj, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error_code": "NON_JSON_RESULT", "error": str(exc)}, ensure_ascii=False))
        return 1
    return code


def fail(code, message, **extra):
    out = {"ok": False, "tool_version": TOOL_VERSION, "error_code": code, "error": message}
    out.update(extra)
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def command_query(db_path, sql, out_path, log_path):
    if not os.path.isfile(db_path):
        return emit(fail("DB_FILE_NOT_FOUND", "数据库文件不存在：%s" % db_path, db_path=db_path), 1)
    statement = (sql or "").strip()
    first = statement.split(None, 1)[0].lower() if statement.split() else ""
    if first not in ("select", "with"):
        return emit(fail("NON_SELECT_QUERY",
                         "仅允许只读 SELECT/WITH 查询；写操作被明确拒绝，不在本工具内执行",
                         statement_first_token=first or None), 1)
    db_abs = os.path.abspath(db_path)
    uri = "file:%s?mode=ro" % urllib.request.pathname2url(db_abs)
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        return emit(fail("DB_CONNECT_FAILED", str(exc), db_path=db_abs, read_only=True), 1)
    try:
        cur = conn.execute(statement)
        columns = [d[0] for d in cur.description or []]
        rows = cur.fetchall()
    except (sqlite3.Error, sqlite3.Warning) as exc:
        conn.close()
        message = str(exc)
        code = "MULTI_STATEMENT" if "one statement at a time" in message else "DB_QUERY_FAILED"
        return emit(fail(code, message, sql=statement,
                         action="保存失败 SQL 与错误；用合法导出重试，失败则不猜字段/数值"), 1)
    finally:
        try:
            conn.close()
        except Exception:
            pass
    out_abs = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)
    with open(out_abs, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if v is None else v for v in row])
    log = {"tool": "db_tool", "tool_version": TOOL_VERSION,
           "db_path": db_abs, "db_sha256": sha256(db_abs),
           "sqlite_version": sqlite3.sqlite_version,
           "sql": statement, "columns": columns, "rows": len(rows),
           "empty_result": len(rows) == 0,
           "export_csv": {"path": out_abs, "sha256": sha256(out_abs)},
           "read_only": True,
           "executed_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if log_path:
        log_abs = os.path.abspath(log_path)
        os.makedirs(os.path.dirname(log_abs) or ".", exist_ok=True)
        with open(log_abs, "w", encoding="utf-8") as fh:
            json.dump(log, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    summary = {"ok": True, "tool_version": TOOL_VERSION, "rows": len(rows), "columns": columns,
               "empty_result": len(rows) == 0, "read_only": True,
               "export_csv": log["export_csv"], "db_sha256": log["db_sha256"],
               "sqlite_version": log["sqlite_version"], "log": os.path.abspath(log_path) if log_path else None}
    return emit(summary)


def main(argv):
    if len(argv) >= 2 and argv[0] == "query" and "--sql" in argv and "--out" in argv:
        sql = argv[argv.index("--sql") + 1]
        out = argv[argv.index("--out") + 1]
        log = argv[argv.index("--log") + 1] if "--log" in argv else None
        return command_query(argv[1], sql, out, log)
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, IndexError) as exc:
        sys.exit(emit(fail("USAGE_ERROR", str(exc)), 2))
