#!/usr/bin/env python3
"""tools/svg2png.py <in.svg> <out.png> [--scale N]

图稿包约定转换工具：把 figure.svg 重新导出为 figure.png。纯标准库；
渲染内核为 Skill 包内 scripts/svgmini.py，按以下顺序定位：
  1) 环境变量 XRD_SVGMINI 指定的 svgmini.py 路径；
  2) 本工具同目录；
  3) 向上最多 5 级目录下的 scripts/svgmini.py。
找不到渲染内核时显式报错退出（退出码 2），不静默产出空图。
"""
import json
import os
import sys


def locate_svgmini():
    cands = []
    env = os.environ.get("XRD_SVGMINI")
    if env:
        cands.append(env)
    here = os.path.dirname(os.path.abspath(__file__))
    cands.append(os.path.join(here, "svgmini.py"))
    d = here
    for _ in range(5):
        d = os.path.dirname(d)
        cands.append(os.path.join(d, "scripts", "svgmini.py"))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("用法: svg2png.py <in.svg> <out.png> [--scale N]\n")
        return 2
    kernel = locate_svgmini()
    if not kernel:
        sys.stderr.write("找不到渲染内核 svgmini.py，请设置环境变量 XRD_SVGMINI\n")
        return 2
    sys.path.insert(0, os.path.dirname(kernel))
    import svgmini
    scale = 2
    if "--scale" in argv:
        scale = int(argv[argv.index("--scale") + 1])
    try:
        canvas, _w, _h = svgmini.render_svg(argv[0], scale=scale)
        svgmini.png_write(canvas, argv[1])
    except Exception as exc:
        sys.stderr.write("渲染失败: %s\n" % exc)
        return 2
    json.dump({"ok": True, "png": argv[1], "size": [canvas.w, canvas.h]},
              sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
