# 交付前自查清单（LaTeX 写作与编译）

按题面四问逐项打勾；任何未打勾项必须出现在 result.json 的 `uncertainty` / `open_findings` 中。

## 1. 编译得通
- [ ] `latex_tool.py compile` 最终 `status:"ok"`（有 PDF、非级联 error=0、无 undefined refs/citations、converged=true）
- [ ] 每条历史报错都定位到 `file:line`，且以 `root_causes` 列表处理（`cascade_suppressed` 记录被抑制的级联数）
- [ ] 编译轮次 ≤ 预期（一般 latex 两遍 + bibtex/biber 一遍；`rounds_used` 已记录）
- [ ] 无「用 `\resizebox`/`\scriptsize` 掩盖溢出」：Overfull \hbox 已按行号修复或显式降级标注

## 2. 改得对（与原文意图 + 模板要求一致）
- [ ] 公式：编号环境与 `\label`/`\eqref` 匹配（星环境不放被引用的 label）；多行公式 align 对齐正确
- [ ] 表格：列声明数 = 每行单元格数（`\multicolumn` 折算）；三线表用 booktabs；数值与原材料逐字一致
- [ ] 交叉引用：所有 `\ref/\cref` 有对应 `\label`，无重复 label，无孤儿 label
- [ ] 参考文献：正文每个 `\cite` 键在 .bib 存在；.bib 无未引用条目；natbib/biblatex 管线与 `\bibliographystyle`/`\printbibliography` 一致
- [ ] 模板必填项：`findings.json` 中 class=`template_required` 为 0（title/author/abstract/关键词等逐项核对）
- [ ] 宏包：无 `pkg_not_loaded` / `pkg_conflict` / `pkg_order`(fail级) / 废弃宏包

## 3. 交得可用
- [ ] `/app/output` 含**可编辑 .tex 工程**（主文件 + 子文件 + .bib），不是只有 PDF/截图/不可编译片段
- [ ] 工程目录结构与原案例一致或改进有据（拆分 \input 记入 change_records）
- [ ] `pdf_preview` 存在且来自最后一次成功编译
- [ ] change_records.json 逐条 file/line/kind/reason，可回滚

## 4. 复现得了
- [ ] `build_env.json` 字段齐备：engine / engine_version / tex_distribution / document_class 版本 / packages 版本表 / fonts_tfm / commands（每轮完整命令）/ rounds_used / source_tree_sha256 / pdf_sha256 / pdf_fingerprint
- [ ] `verify` 通过（PDF 哈希与源码树哈希一致）
- [ ] `rebuild` 在同环境重放命令：`content_identical:true`（若字节不一致，note 写明 /ID 级差异）
- [ ] 他人按 build_env.json 可搭环境：发行版名+版本、必要宏包清单已写

## 5. 结构化输出
- [ ] result.json：case_id / status / outputs / sources / uncertainty / change_records 全在
- [ ] case.json 点名的 output_contract 字段逐项非空或有缺口说明
- [ ] compile_status=ok 时附 build_env + pdf_sha256（否则 result --check 不放行）
- [ ] gain 对照块（若做）：same_input/same_permission/same_budget=true，指标来自实测 JSON，`gain --check` 通过
- [ ] 材料不足 / 无法判断 / 运行失败三类已在 uncertainty 分别说明，未编造软件状态或数据
