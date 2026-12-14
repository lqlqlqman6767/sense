# 招生计划匹配系统（ABC）

把**招生计划表（A）**与**官网录取数据（B）**按院校、省份、专业等规则匹配起来，输出三张表：
`ASHEET`（A 全量）、`BSHEET`（B 全量）、`匹配表`（只含匹配成功的行，并回填官网分数）。

---

## 一、环境

| 项 | 要求 |
|---|---|
| Python | 3.13（本机 3.13.3） |
| 依赖 | `pip install -r requirements.txt` |
| 测试依赖 | `pip install -r requirements-dev.txt` |

```text
pandas==3.0.5  numpy==2.5.2  openpyxl==3.1.5  python-calamine==0.8.3
pytest==9.1.1  hypothesis==6.169.2（仅测试用）
```

> 本机固定解释器：`C:\Users\kaopuai\PycharmProjects\WelcomeScreen\.venv\Scripts\python.exe`

---

## 二、快速开始

### 2.1 从 GitHub 克隆

> 仓库根目录**就是本项目根目录**（`main.py` 直接在根下），克隆后不需要再进 `ABC` 子目录。

```powershell
git clone -b refactor-20261110 https://github.com/lqlqlqman6767/sense.git
cd sense
pip install -r requirements.txt
```

### 2.2 配置并运行（3 步）

1. 打开 `config.py`，改顶部 4 个路径：

```python
INPUT_A       = resolve_path(r"...\招生计划.xlsx")
INPUT_B       = resolve_path(r"...\官网数据.xlsx")
OUTPUT        = resolve_path("output/匹配结果.xlsx")
KEYWORD_REPORT= resolve_path("output/备注关键词候选.csv")
```

2. 保存，直接运行（IDE 的“运行参数”留空）：

```powershell
python main.py
```

3. 启动时会先打印 `[路径] A 输入 / B 输入 / 输出 / 关键词报告`，先确认这四行再让它跑。

命令行也可以临时覆盖（输出目录会同时放诊断报告）：

```powershell
python main.py --input-a A.xlsx --input-b B.xlsx --output 独立目录\匹配结果.xlsx
```

> 输出路径与任一输入相同会被拒绝，避免覆盖源数据。

---

## 三、输入要求

### A 表（招生计划）

必需列：`专业标签`、`批次类型`、`编号`，以及 `院校名称`、`生源地`、`专业名称` 等常规列（缺列直接报 `FatalDataError`，不会写任何文件）。

### B 表（官网数据）

必需列：`标签`、`批次`，以及 `院校`、`省份`、`专业名称` 等。

### 说明

- 列名映射集中在 `config.A_COLUMNS` / `config.B_COLUMNS`，改名只改这里。
- A 的层次读 `专业层次`，B 的备注读 `关键字`。
- B 的 `招生类型`、`计划性质` **不参与匹配**。
- A 的 `批次`（长文本）不参与匹配，只用 `批次类型`。
- 支持 `.xlsx`（`calamine` 优先，OOM 时 `<= 50 MB` 自动回退 `openpyxl`，`> 50 MB` 快速失败提示清理或转 CSV）和 A 表 `.csv`。

---

## 四、输出

一个工作簿，三张表：

| 表 | 内容 |
|---|---|
| `ASHEET` | A 全部行 + `match_status / match_rule / match_level_cn / reason / reason_desc / risk / B_ID` |
| `BSHEET` | B 全部行（含被过滤行的原始值）+ `匹配状态 / 关联e_id / B_ID` |
| `匹配表` | **只保留 `match_status = MATCH` 的行**：A 原列 + B 四元数据（入库ID/轮次编号/任务编号/单元编号）+ 四判定列；12 个评分列按最终 B 回填 |

评分回填规则：

- 只对 MATCH 行处理；B 对应值为有效数字（含 0）→ 基础列和对应“最近一年”列同时写入同一值
- B 对应值为空或非法 → 各列保留 A 原值
- ASHEET / BSHEET 的原始数据始终不动

同目录另出诊断 CSV：`硬规则取值对照*.csv`、`硬规则淘汰统计*.csv`、`备注关键词候选*.csv`。

---

## 五、匹配流程（简版）

```text
读取校验 → B 过滤 → A 按「院校+省份」预筛
→ 标准化（省份/批次/层次/科类/专业名主体/专业标签/备注关键词）
→ 召回（同院校+省份+专业主体+征集）
→ 硬规则淘汰（科类、专业组、批次性质、标签、性别、关键词互斥；单侧为空不淘汰）
→ 排序（见下）
→ 全局一对一分配（延迟接受）
→ 冲突释放 → REVIEW 补救 → 二次匹配 → 末位一对一 → R703
→ R704 备注相似度兜底（>0 即可，最高分唯一才配）
→ 最终一对一（标签优先、科类区分、互相唯一且不冲突）
→ U04/R705 标记 → 赋分 → 输出
```

排序字段（高 → 低）：

```text
层次 → 科类 → 专业组代码 → 专业代码 → 批次性质
→ 专业标签（完全相同 > 一方包含 > 双方都空 > 单侧为空）
→ 性别 → 关键词命中 → 名称软证据 → 结构备注 → 弱冲突
```

---

## 六、几个关键规则

- **专业标签**：A`专业标签` ↔ B`标签`，按集合比较。
  - 双方都有且互不包含 → 淘汰；
  - **B 有标签、A 没有 → 淘汰（不配）**；
  - A 有标签、B 为空 → 允许匹配，记 `R705` 弱匹配并标风险“专业标签单侧为空”。
- **批次性质**：A`批次类型` ↔ B`批次`；B 的“普通批”映射为“普通类”；双方都有且不同 → 淘汰。
- **备注相似度**：通用「无序片段字符二元组 Dice」，只取 A`专业备注` ↔ B`关键字`，比较前剥离“办学地点…”片段；阈值 `0.000001`（即任意非零相似度都算过线），无额外分差。
- **冲突释放**：被 B 资源冲突挡住的 A 放回池子，按“证据分”重配——科类、专业组、批次、标签、性别、关键词、相似度一起算；一方缺失不加不减；分数相同不配。
- **相似度参与分配**：分配阶段允许带候选的并列 U02 进场，用备注相似度提取唯一最高候选参与延迟接受竞争（结构化唯一候选严优先于并列组相似度破平候选；同为相似度破平时高相似度优先）；双方都有文本但相似度为 0 的候选不可配。二次匹配同样把相似度按 0–1 计入得分。
- **征集批严格隔离**：B 侧同时读取 `批次` 含“征集”与 `是否征集` 列（`1/是/true/yes`），召回键、硬冲突检查与全部补救通道均严格隔离征集与非征集记录。
- **最终一对一**：全部跑完后，同范围内 A、B 各剩一条且硬规则不冲突 → 配上；多条时按标签 > 科类区分，分不出就不配。

### 状态与原因

| 状态 | 含义 |
|---|---|
| `MATCH` | 已匹配（含弱匹配） |
| `REVIEW` | 多候选无法区分 / 资源冲突等，未配 |
| `UNMATCH` | 无候选 |

原因码：`U01` 无候选、`U02` 多候选无法区分、`U03` B 资源冲突、`U04` 硬字段冲突、`U05` 证据不足。

---

## 七、项目文件

| 文件 | 作用 |
|---|---|
| `main.py` | 入口：读表、跑流程、写三张表 |
| `config.py` | 全部路径、列名、规则参数 |
| `loader.py` | 读 Excel/CSV、列校验、B 过滤、生成 B_ID |
| `normalizer.py` | 标准化：省份、批次、层次、科类、专业名、标签集合、备注关键词 |
| `index.py` / `candidate.py` | 索引与候选召回 |
| `hard_rules.py` / `hard_rules_pipeline.py` | 专业标签、批次性质等硬规则 |
| `resolver.py` / `rule_engine.py` | 排序键、规则编号、风险 |
| `global_check.py` | 全局一对一分配（延迟接受） |
| `conflict_check.py` | 配对冲突检查（各阶段共用） |
| `review_fallback.py` / `review_second.py` / `last_pair.py` | 补救阶段 |
| `unique_claim.py` | R703 唯一对唯一 |
| `similarity_fallback.py` | R704 备注相似度兜底 |
| `remark_parser.py` / `remark_compare.py` | 备注结构化解析与比较 |
| `assign.py` | 赋分回填 |
| `selftest_new_schema.py` | 结果自检 |
| `remark_tags.json` | 备注关键词词典 |
| `data/批次.csv` | 批次对照表 |
| `tests/` | 单元测试与属性测试 |

---

## 八、测试

```powershell
# 全量（约 1 分钟）
python -m pytest tests -q -p no:cacheprovider

# 单个文件
python -m pytest tests/test_v3_rules.py -q -p no:cacheprovider

# 关键词过滤
python -m pytest tests -q -k "similarity or r704"
```

当前：**608 passed, 2 skipped**。

### 测试文件（均在 `ABC/tests/` 下）

公共文件：

- `tests/conftest.py` —— pytest 公共配置（sys.path、Hypothesis profile、真实数据防护）
- `tests/factories.py` —— 合成 A/B 表、批次表、省份清单的夹具
- `tests/reference.py` —— 测试用朴素参考实现（不进入生产）
- `tests/strategies.py` —— Hypothesis 生成器

用例文件（按主题）：

**规则与标签**

- `tests/test_v3_rules.py`
- `tests/test_v3_fixes.py`
- `tests/test_rank_key.py`
- `tests/test_weak_conflict.py`
- `tests/test_professional_label_migration.py`
- `tests/test_remark_keyword_additions.py`
- `tests/test_tag_mask_examples.py`
- `tests/test_hard_rule_diagnostics.py`
- `tests/test_conflict_check.py`

**分配与兜底**

- `tests/test_global_check.py`
- `tests/test_issue_fixes_20261209.py`
- `tests/test_post_remedy_channels.py`
- `tests/test_resolver_decide.py`
- `tests/test_resolver_edges.py`
- `tests/test_r703_r704.py`
- `tests/test_similarity_fallback_v2.py`
- `tests/test_gender.py`

**标准化**

- `tests/test_normalizer.py`
- `tests/test_normalize_tables.py`
- `tests/test_batch_tables.py`
- `tests/test_batch_early.py`
- `tests/test_field_sources.py`
- `tests/test_subject_b_examples.py`
- `tests/test_vec_map.py`

**属性测试（hypothesis）**

- `tests/test_prop_batch_clean.py`
- `tests/test_prop_batch_roundtrip.py`
- `tests/test_prop_idempotent.py`
- `tests/test_prop_major_group.py`
- `tests/test_prop_number.py`
- `tests/test_prop_province.py`
- `tests/test_prop_remark_cross_source.py`
- `tests/test_prop_remark_reference.py`
- `tests/test_prop_subject.py`

**输入输出契约**

- `tests/test_input_contract.py`
- `tests/test_output_contract_real.py`
- `tests/test_output_schema.py`
- `tests/test_match_only_sheet.py`
- `tests/test_match_metadata.py`
- `tests/test_match_scores.py`
- `tests/test_main_smoke.py`

**配置与运行路径**

- `tests/test_config.py`
- `tests/test_config_new_validation.py`
- `tests/test_config_normalizer_checks.py`
- `tests/test_run_paths.py`

**其他**

- `tests/test_loader.py`
- `tests/test_plan_tags.py`
- `tests/test_preview_b_batch.py`
- `tests/test_static_no_plan_type.py`

结果自检脚本：`selftest_new_schema.py`（用法见“使用文档”的自检一节）。

## 九、已知限制

完整评估与已修复记录见 [问题与解决方案](问题与解决方案.md)，当前保留限制：

1. **上游专业标签缺标**：部分批次 A 表专业标签局部为空或 B 表 `标签` 列漏提 `关键字` 专项词时，标签规则会退化；程序已增加分省“本次匹配范围内全为空”告警，根治仍需源头补标。
2. **备注关键词词典维护**：`remark_tags.json` 需定期巡检补充，且不得将通用词设为专用标签的同义词。
3. **弱匹配与低分行复核**：相似度阈值保持 `>0`（避免误杀长备注稀释的真匹配），`R704/R705` 弱匹配与 `REVIEW` 仍需人工抽检复核。
4. **超大声明范围 Excel**：`calamine` 内存不足时，`<= 50 MB` 自动回退 `openpyxl` 并给出清理提示，`> 50 MB` 直接快速失败并提示清理空行空列或改存 CSV。

## 十、文档索引

- [当前代码逻辑与业务说明](当前代码逻辑与业务说明.md) —— 规则与流程的实现口径
- [使用文档](招生计划匹配系统使用文档.md) —— 怎么配、怎么跑、怎么看结果
- [维护文档](招生计划匹配系统维护文档.md) —— 改规则、排错、测试
- [问题与解决方案](问题与解决方案.md) —— 当前问题、已修复问题与方案
- [变更记录](变更记录.md) —— 每次代码改动与回退方法
