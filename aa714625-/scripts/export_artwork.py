#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""export_artwork.py — 按技术要求导出科研图稿并实测预检（平台约定调用方式）：

    python3 export_artwork.py <要求.json> <作图脚本.py> <输出目录>

作图脚本由平台随案例提供，须含 make_figure()（返回 matplotlib Figure）。
本脚本负责：读取规范 → 调用 make_figure() → 按规范导出 TIFF/PDF/EPS →
用纯标准库 preflight_tool 对真实文件逐项实测 → 写出 preflight.json 与
result.json。任何一步失败都诚实降级记 failed/partial，绝不伪造产物或
预检数值。退出码 0=全部指标通过 1=有指标未过或硬失败 2=用法错误。
"""
import datetime
import importlib.util
import json
import os
import platform
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import preflight_tool as pf  # noqa: E402

SKILL_VERSION = "1.0.0"


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_figure_module(script_path):
    spec = importlib.util.spec_from_file_location("figure_script", script_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "make_figure"):
        raise RuntimeError("FIGURE_SCRIPT_INVALID: 作图脚本缺少 make_figure() 函数")
    return mod


def _apply_rcparams(spec):
    """把技术要求落到 matplotlib rcParams（在导入 pyplot 前后设置均可）。"""
    import matplotlib
    rc = {}
    if spec.get("font_family"):
        rc["font.family"] = spec["font_family"]
    if spec.get("font_size_pt"):
        rc["font.size"] = spec["font_size_pt"]
    if spec.get("min_line_width_pt"):
        rc["lines.linewidth"] = max(0.1, float(spec["min_line_width_pt"]))
        rc["axes.linewidth"] = max(0.1, float(spec["min_line_width_pt"]))
    # 需要嵌入字体时优先 Type42（TrueType 子集嵌入），否则默认 Type3 同样内嵌
    rc["pdf.fonttype"] = 42
    rc["ps.fonttype"] = 42
    matplotlib.rcParams.update(rc)


def _reference_text_ops(fig):
    """期望文本算子数：对同一 Figure 做一次内存参考渲染（PDF），用纯标准库
    解析器实测其 BT 文本块数。基线本身也是实测值，来源写入 evidence。"""
    import io
    buf = io.BytesIO()
    fig.savefig(buf, format="pdf")
    info = pf.parse_pdf(buf.getvalue())
    return info["text_blocks"]


def _export_tiff(fig, spec, out_path):
    """TIFF：颜色模式/压缩/dpi 全部真实写入；CMYK 经 PIL 真实转换。"""
    dpi = float(spec["dpi"])
    comp_map = {"none": None, "lzw": "tiff_lzw", "zip": "tiff_adobe_deflate",
                "packbits": "packbits", "jpeg": "jpeg"}
    comp = comp_map[spec.get("compression", "none")]
    color = spec.get("color_mode", "RGB")
    try:
        import io
        from PIL import Image
    except ImportError:
        # 无 PIL：退化为 matplotlib 直接 TIFF（仅 RGB、无压缩保证），如实记录
        fig.savefig(out_path, format="tiff", dpi=dpi)
        return {"degraded": "PIL 不可用，CMYK/压缩要求未强制执行", "via": "matplotlib"}
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi)
    buf.seek(0)
    img = Image.open(buf)
    if color == "CMYK":
        img = img.convert("CMYK")
    elif color == "GRAY":
        img = img.convert("L")
    elif spec.get("transparency") == "preserve":
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA")
    else:  # flatten：把 alpha 真实合成到白底，交付不透明 RGB
        if img.mode == "RGBA":
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
    kwargs = {"dpi": (dpi, dpi)}
    if comp:
        kwargs["compression"] = comp
    img.save(out_path, format="TIFF", **kwargs)
    return {"via": "PIL", "mode": img.mode, "compression": comp or "none"}


def export(spec, figure_script, out_dir):
    """执行导出+预检，返回 (result_dict, preflight_dict)。不 sys.exit。"""
    started = _utcnow()
    os.makedirs(out_dir, exist_ok=True)
    result = {"status": "failed", "skill": "spec-compliant-figure-export",
              "skill_version": SKILL_VERSION,
              "artifacts": {}, "preflight_summary": {},
              "run": {"skill_version": SKILL_VERSION, "tool_version": pf.VERSION,
                      "python_version": platform.python_version(),
                      "started_at": started},
              "lineage": {"inputs": [
                  {"path": os.path.abspath(figure_script),
                   "sha256": pf.sha256_file(figure_script),
                   "role": "figure_script"},
                  {"path": os.path.abspath(spec["_spec_path"]),
                   "sha256": pf.sha256_file(spec["_spec_path"]),
                   "role": "requirements"}]},
              "gain": {"measured_by": "python3 scripts/preflight_tool.py gain "
                                     "baseline_result.json result.json",
                       "note": "无同输入基线时增益数值保持 null，禁止自报"},
              "issues": [], "unchecked": [], "change_log": []}

    fmt = spec["format"]
    out_name = spec["file_name"]
    out_path = os.path.join(out_dir, out_name)
    pre_path = os.path.join(out_dir, "preflight.json")

    # 1) 载入图稿
    try:
        import matplotlib
        matplotlib.use("Agg")
        _apply_rcparams(spec)
        mod = _load_figure_module(figure_script)
        fig = mod.make_figure()
    except Exception as exc:
        result["issues"].append({"code": "FIGURE_SCRIPT_FAILED",
                                 "detail": "%s: %s" % (type(exc).__name__, exc),
                                 "traceback": traceback.format_exc()[-1500:]})
        return result, None

    # 2) 物理尺寸（英寸 = mm/25.4）
    try:
        fig.set_size_inches(spec["width_mm"] / 25.4, spec["height_mm"] / 25.4)
    except Exception as exc:
        result["issues"].append({"code": "SIZE_APPLY_FAILED",
                                 "detail": str(exc)})
        return result, None

    # 3) 按格式导出
    try:
        meta = {}
        if fmt == "tiff":
            meta = _export_tiff(fig, spec, out_path)
        elif fmt == "pdf":
            fig.savefig(out_path, format="pdf")
            meta = {"via": "matplotlib pdf backend"}
        elif fmt == "eps":
            if spec.get("transparency") == "preserve":
                result["issues"].append({
                    "code": "TRANSPARENCY_UNSUPPORTED_FORMAT",
                    "detail": "EPS 无透明度模型，PostScript 后端将透明图元渲染为不透明"
                              "（压平）；preserve 要求无法满足，如实记录不伪造"})
            fig.savefig(out_path, format="eps")
            meta = {"via": "matplotlib ps backend",
                    "note": "EPS 不支持透明度，透明图元被压平"}
        if meta:
            result["run"]["export"] = meta
    except Exception as exc:
        result["issues"].append({"code": "EXPORT_FAILED",
                                 "detail": "%s: %s" % (type(exc).__name__, exc),
                                 "traceback": traceback.format_exc()[-1500:]})
        return result, None

    # 4) 文本算子期望数（内存参考渲染实测），交给预检对照交付文件内容流
    spec = dict(spec)
    if not spec.get("expected_text_count"):
        try:
            spec["expected_text_count"] = _reference_text_ops(fig)
            result["run"]["text_baseline"] = "in-memory reference render, measured not assumed"
        except Exception as exc:
            result["unchecked"].append(
                {"metric": "text_render_ops", "reason": "参考渲染失败，未编造期望数: %s" % exc})

    # 5) 对真实导出文件逐项实测预检
    pre = pf.build_preflight(spec, spec["_spec_path"], out_path)
    with open(pre_path, "w", encoding="utf-8") as fh:
        json.dump(pre, fh, ensure_ascii=False, indent=2)

    failed_metrics = [c["metric"] for c in pre["checks"]
                      if c["applicable"] and c["pass"] is False]
    skipped = [c["metric"] for c in pre["checks"] if not c["applicable"]]
    result["artifacts"] = {
        "file": {"path": os.path.abspath(out_path), "sha256": pf.sha256_file(out_path)},
        "preflight": {"path": os.path.abspath(pre_path), "sha256": pf.sha256_file(pre_path)}}
    result["preflight_summary"] = {"all_pass": pre["all_pass"],
                                   "failed_metrics": failed_metrics,
                                   "checks_total": len(pre["checks"]),
                                   "fatal_errors": pre["fatal_errors"]}
    result["unchecked"] = [{"metric": m, "reason": "该格式不适用，未编造数值"}
                           for m in skipped]
    if pre["all_pass"]:
        result["status"] = "ok"
    elif pre["fatal_errors"]:
        result["status"] = "failed"
    else:
        result["status"] = "issues"
    return result, pre


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    req_path, figure_script, out_dir = argv
    try:
        raw = pf.load_json(req_path)
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": "SPEC_UNREADABLE",
                          "detail": str(exc)}, ensure_ascii=False))
        return 1
    spec, errors = pf.normalize_spec(raw)
    spec["_spec_path"] = req_path
    if errors:
        print(json.dumps({"status": "failed", "error": "SPEC_INVALID",
                          "errors": errors}, ensure_ascii=False, indent=2))
        return 1
    result, pre = export(spec, figure_script, out_dir)
    res_path = os.path.join(out_dir, "result.json")
    with open(res_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"status": result["status"],
                      "all_pass": result["preflight_summary"].get("all_pass"),
                      "failed_metrics": result["preflight_summary"].get("failed_metrics"),
                      "outputs": {"file": result["artifacts"].get("file", {}).get("path"),
                                  "preflight": result["artifacts"].get("preflight", {}).get("path"),
                                  "result": os.path.abspath(res_path)}},
                     ensure_ascii=False, indent=2))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
