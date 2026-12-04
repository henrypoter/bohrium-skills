# -*- coding: utf-8 -*-
"""最小示例作图脚本（接口示意，非平台正式案例）：
平台测试案例会提供同接口的 make_figure()，返回 matplotlib Figure。"""
import math


def make_figure():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(85 / 25.4, 55 / 25.4))
    xs = [i / 10 for i in range(61)]
    ax.plot(xs, [1 - math.exp(-x) for x in xs], lw=0.7, color="#1f77b4",
            label="k1 = 0.5 s⁻¹")
    ax.plot(xs, [1 - math.exp(-2 * x) for x in xs], lw=0.7, color="#d62728",
            ls="--", label="k2 = 2.0 s⁻¹")
    ax.set_xlabel("t / s", fontsize=7)
    ax.set_ylabel("fraction α", fontsize=7)
    ax.set_title("relaxation β-fit", fontsize=7)
    ax.tick_params(labelsize=6)
    ax.legend(fontsize=6, frameon=False)
    fig.tight_layout(pad=0.4)
    return fig
