# REVISION —— sci-figure v1.0.0 构建与变更记录

## v1.0.0（2026-12-05）产品化构建

**目标**：从 12 月赛科研绘图赛道 10 道题的参赛提交，重构为符合 DSH 规范的可分发科研绘图工作台插件。

### 架构

- 单一 CLI 引擎 `skills/sci-figure/scripts/figkit.py`（19 命令），统一 JSON 信封（status/metrics/violations/unchecked/next_actions/artifacts/sha256）与退出码语义（0=通过/1=违例/2=错误），全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`（信封+哈希绑定）、`img`（PNG/JPEG 基线/TIFF/BMP 编解码+边缘检测+像素比对）、`vecdoc`（SVG 解析/光栅化/版面几何/颜色归一）、`stat`（重复聚合/算术几何均值/SD/SEM/CI95/单位换算/标定/循环指标）。
- 命令模块：`checks`（C1 风格/C2 语义/C3 边界）、`chartkit`（C4 数据对账）、`exportkit`（C5 渲染/矢量/导出/预检）、`deliver`（audit/gain/spec/selftest）。
- DSH bundle：`index.js` 按官方 bundled-skill 模式（`registerProvider` + `resourceBase=directory`）注册 Skill；`tool.js` 把引擎暴露为 `defineTool` 工具；两行独立、互相解耦。

### 与参赛版本的差异

1. 10 份提交中重复实现的图像编解码/几何/统计内核 → 单一 `lib/` 实现（去重约 4 倍代码）。
2. 剥离题面专用性（固定案例编号/文件名），改成 `templates/*.json` 通用规格模板 + `cmd_spec` 打印。
3. 按 12 月赛 0 分教训改 AI 优先工作流：任何脚本失败都有人工接管路径并诚实写 `unchecked`，绝不把像素级工作全压在自制解码器上。
4. 统一 `audit`/`gain` 交付总闸语义，增益强制同输入同权限五元签名。

### 构建期修复的真实缺陷

- `figkit.py` argparse `nargs="*"` positional 与选项混排吞参 → dispatch 合并 rest（`check style --config X a.svg` 与 `check style a.svg --config X` 两种顺序等价）。
- 出错信封的 `command` 字段丢子命令名 → 统一 `_cmd_key`。
- 调度器在 PASS 时用信封覆盖 `--out` 数据文件（stats/spec/preflight）→ 改为各命令自持产物，调度器只持久化 check 报告。
- `check style` 与 `spec` 模板 shape 不一致（palette dict 未含 background/text、fonts/lines dict 未展开）→ 加模板形态归一。
- **PNG 边缘裁切误报**：`preflight` PNG 分支把白底图稿天然白边当裁切（bench 实测纯白 PNG 也失败）。改为只对「某边纯黑条带」判裁切框；selftest 与 bench 各固化黑白双向回归用例（77/77、61/61 全绿）。
- 初始导出样例宽高比与画布不符 → preflight 如实报 `SIZE_MISMATCH`+`PIXEL_DPI_MISMATCH`（判定本身正确），样例规格改为匹配画布。

### 验证

- `figkit.py selftest`：77/77（stat 55 / img 7 / vecdoc 6 / exportkit 9）。
- `bench/bench_run.py`：61/61（19 命令 × 正向零误杀 + 变异必命中 + 鲁棒性），3 次独立运行一致。
- 样例闭环：`samples/` → `artifacts/`（00–09），audit 对真实导出产物 0 违例，篡改反例 3 码必中。
- DSH 插件模拟加载：skill provider 注册、候选发现、正文加载、resourceBase 绝对路径、tools 缺失时优雅跳过，全部通过（Node 模拟 cordis ctx）。

### 限制

见 `README.md` 限制节：纯标准库解码器覆盖子集，渐进式 JPEG/隔行 PNG/特殊 TIFF/PDF 特性诚实降级；render/export 用内置点阵/Type3 字体；大图纯 Python 处理较慢。
