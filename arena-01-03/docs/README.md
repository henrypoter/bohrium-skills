# 文献翻译可核验 Skill（sci-lit-translate-verifiable）— 方法与复用说明

赛道 reading ｜ 题号 阅读03｜文献翻译 ｜ challenge: product-arena-01-5a9928c1

## 0. 一句话定位
选定的突破方向是 **术语一致性 + 双语段落对照 + 译文核验** 的闭环：
不是"给一个更好的翻译提示词"，而是把译文放进一条**可复算、可回原文、可判 FAIL** 的机检流水线。
任何一处术语漂移、漏段、数字单位丢失、引用被改写、把不确定写成事实，都会被脚本以非零退出码拦下。

## 1. 依赖与运行环境
- 仅 **Python 3.8+ 标准库**（argparse/json/re/hashlib/zlib/os/sys/tempfile）。无 pip 安装、无网络、无外部服务。
- 文件：`scripts/term_tool.py`、`scripts/pdf_text.py`、`scripts/validate_result.py`、`scripts/glossary_bank.py`。
- 平台约定：输入 `/input/case.json`、`/input/task.md` + 论文材料；工作目录 `/app/work`；交付 `/app/output`。
  本仓库所有命令都写成 `python3 scripts/... --out ...` 形式，路径由参数给定，不依赖作者个人文件。

## 2. 输入要求
| 输入 | 要求 | 不满足时 |
|-|-|-|-|
| 文本层（txt/md/抽取后的 paper.txt） | 非空、可逐字复制 | `manifest.anomalies.empty_text_layer` → cannot_determine |
| PDF | 有文字层（可用 `pdf_text.py` 自检） | 退出码 3（无文字层）/ 4（乱码超标） |
| 语言 | 单一源语言（英→中为主，其他方向同样可用） | `language_mixed` 信号 + `dominant_language` 建议 |

## 3. 数据结构与约定
### 3.1 manifest.json（extract 输出）
`paragraphs[]`：`para_id`（P0001…，原文顺序）、`page_start/page_end`、`type`（body/heading/caption）、
`text`、`sha256`、`cross_page`（跨页/跨栏接续标记）、`dup_of`（完全重复段，如跨页页眉）、`flags`、
`anomalies`（empty_text_layer / low_text_yield / replacement_char_count / nul_char_count /
language_mixed / cjk_char_count / latin_char_count / dominant_language）。
`normalized_full_text` 保留 `<<<PAGE n>>>` 记号，供逐字引文回查。

### 3.2 段号与对齐约定
- 段号即契约：`translation_map.json`、`bilingual.md`、`result.bilingual[]` 三处段号必须一致；
- 跨页接续段在 `flags` 里写 `cross_page_joined_from:P00xx`，可回溯被合并的原始段；
- 页码写首页码（`3`）或区间（`3-4`），validate 会核对首页码与 manifest 是否一致。

### 3.3 未译标注规则（六态）
| status | 含义 | 是否计入覆盖 | 附加要求 |
|-|-|-|-|
| translated | 已译 | 是 | translation 非空 + source_excerpt 逐字回查 |
| uncertain | 译不准/存疑 | 是 | **rationale 必填**（缺 → FAIL），进 review_list |
| untranslated | 未译 | 否 | 直接 FAIL（align_untranslated），需改状态或补译 |
| duplicate_review | 重复块免译 | 是 | 须对应 manifest.dup_of |
| skipped_heading | 栏目标记保留 | 是 | rationale 必填 |
| skipped_header_footer | 页眉页脚免译 | 是 | rationale 必填 |

## 4. 关键方法与判定口径
- **术语真执行**：`terms` 不检查"提示里有没有写术语表"，而是对每个 `locked` 术语逐段核对
  「原文出现 ⇒ 译文含唯一登记译名」。命中记 hit，未命中记 miss 并给出译文摘录；
  一致率 = hit/(hit+miss)，由脚本算，人不得填。
- **锚点核验**：数字+单位（约 60 个单位白名单，含 µm/µmol/mA/cm²/wt% 等）、公式编号
  （`(3)`/公式(3)/式3 均可，不接受裸数字蒙中）、图表编号（`Figure 2`→ 图 2/Figure 2，
  不接受 "128" 里的 2）、文献编号（`[12]`、`Zhang et al. (2021)`）、否定与限定逻辑词
  （not/without/unless/only/although/however/provided that/because…，每词给中文允许线索集，
  任一命中即通过，避免同义表达误杀）。
- **防编造**：`result.metrics` 三个核心数字必须与 `align/terms/anchors` 完全一致，
  `evidence.quote`、`source_excerpt` 必须逐字回查到原文，凭空增段/改引文一律 FAIL。
- **稳定性**：全流程幂等——同输入重跑两次指标一致（段号、哈希、计数均由文本决定）。

## 5. 换学科怎么复用（新案例迁移成本）
1. 直接跑 §4 七步命令链，无需改代码；
2. 术语草稿由 `glossary` 自动出，`--stop-term` 传入本学科噪声词（刊名、常用动词）；
3. 单位/逻辑词扩展点：`term_tool.py` 的 `UNITS`、`NEG_CUES`、`STOPWORDS` 三处常量，
   追加一行即可（bench 用同一条命令验证不误杀）；
4. 跨案例术语沉淀：`glossary_bank.py merge/check`，异译名冲突必须人工裁决，不静默覆盖。

## 6. 限制（诚实声明）
- 只做**文本层**翻译核验；公式/表格为图片、扫描件的图像内容不在能力范围（记 gap，不猜）。
- `anchors` 的否定/限定判定是**线索级**（原句有 not，译文须出现"不/未/无/没有/并非/非"之一），
  不等价于语义级蕴含；漏判可能，误杀已尽量通过允许线索集压低，最终以人工 review_list 收口。
- 数字一致性是**符号级**（值+单位须在译文出现），不校验数值换算是否正确。
- 术语抽取是启发式（频次+后缀+缩略+连字符），候选需人工复核，本 Skill 不假装自动定术语。

## 7. 自评与复现
```bash
python3 bench/bench_run.py        # 正向零误杀 + 变异必命中，末行打印 X/Y 全绿
```
bench 覆盖：正向 6 项（两条完整管线、跨页识别、uncertain→partial 不误杀、gain 正常计算、
PDF→文本层→分段闭环、术语库无冲突合并），变异 26 项（术语漂移/未填译名/只写不执行、漏段、
重复段号、段序错乱、凭空增段、图注漏译、数字单位篡改、公式/图表/引用编号丢失、否定翻转、
限定词丢失、不确定段无依据、编造引文、编造指标、gain 输入不一致、空文字层、乱码信号、
扫描件退出码 3、术语库冲突静默覆盖、uncertain 误杀回归）。

## 8. 版本与维护
- v1.0.0（2026-12-04）首版：四问机检化 + 七步闭环 + 术语库。
- 变更纪律：改判定口径必同步加 bench 变异用例；`SKILL.md` 的判据表必须与脚本 check 名一一对应。
