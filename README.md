# 招生计划匹配系统

将招生计划 A 表与官网 B 表按“院校名称 + 生源地 + 专业名称主体 + 征集标记”召回，先过硬规则（科类、专业组、批次类型、专业标签、性别、关键词组），再排序与全局一对一分配，最后执行 R703、R704；专业标签单侧空而配上的记 R705。

## 当前文档

- [当前代码逻辑与业务说明](当前代码逻辑与业务说明.md)
- [问题记录](问题记录.md)
- [维护文档](招生计划匹配系统维护文档.md)
- [使用文档](招生计划匹配系统使用文档.md)
- `Claude交接说明.md`（本次未修改）

## 输入与必需列

在 `config.py` 修改 `INPUT_A` / `INPUT_B`（支持 `.xlsx`；A 也可 `.csv`）。

系统要求的 5 个必需列（缺一即 `FatalDataError`，不写任何文件）：

```text
A 专业标签（默认列名 专业标签）
B 专业标签（默认列名 标签）
A 批次性质（默认列名 批次类型）
B 批次性质（默认列名 批次）
A 编号（默认列名 编号）
```

其他列名映射见 `config.A_COLUMNS` / `config.B_COLUMNS`。A 的层次读 `专业层次`，B 的备注读 `关键字`，`招生类型` 不参与匹配。

## 输出

单工作簿三张表：

```text
ASHEET   A 输入全部原始列 + match_status/match_rule/match_level_cn/reason/reason_desc/risk/B_ID
BSHEET   B 输入全部原始列 + 匹配状态/关联e_id/B_ID
匹配表   A 输入全部原始列 + B 四元数据（入库ID/轮次编号/任务编号/单元编号）+ ASHEET 四判定（match_status/match_rule/match_level_cn/risk）；**仅保留 status=MATCH 行**；12 个评分目标列按最终 B 回填（MATCH 有 B 有效值含 0 则基础+最近一年回填；B 空则各列保留 A 原值；非 MATCH 行不写入匹配表）
```

另写两个诊断 CSV（与结果工作簿同目录、后缀一致）：

```text
硬规则取值对照{后缀}.csv
硬规则淘汰统计{后缀}.csv
```

## 运行（推荐：改 config 顶部路径，直接运行）

1. 打开 `config.py`，只改顶部这 3 个人工路径（`KEYWORD_REPORT` 也在这 4 行内）：
   - `INPUT_A`
   - `INPUT_B`
   - `OUTPUT`
2. 保存，直接运行 `main.py`；IDE 的“运行参数/程序实参”保持为空。
3. 启动时先打印 `[路径] A 输入 / B 输入 / 输出 / 关键词报告`，先确认这四行再跑。

```powershell
cd C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC
python main.py
```

如果 IDE 里残留了 `--input-a` / `--input-b` / `--output`，它们会优先于 config，请清空一次。

## 可选：命令行覆盖

只有临时换文件时才用参数（输出目录会承载诊断/关键词等副报告；输出与任一输入相同会被拒绝）：

```powershell
python main.py --input-a <A.xlsx> --input-b <B.xlsx> --output <独立目录\匹配结果.xlsx>
```


## 关键规则

- 专业标签：A `专业标签` vs B `标签`，按集合包含比较；仅双方都非空且不满足子集才淘汰；仅一方为空允许匹配并记 R705（弱匹配、风险“专业标签单侧为空”）。
- 批次性质：A `批次类型` vs B `批次`；B 的“普通批”映射为“普通类”；未知不判冲突并记“批次性质缺失”。
- A 的 `批次` 列默认不参与匹配（`A_BATCH_PARTICIPATES_AS_REMARK=False`）；A 层次读 `专业层次`；A 征集标记恒为否。
- 已删除：计划标签（含 `A计划标签`/`B计划标签`）、“提前”三态；启动不再读 `data/Detail-sort.xlsx`。
- R703 默认 `on`，R704 默认开启（阈值 0.20、默认无额外差距；通用无序备注相似度）；均位于流程最后，配对前过共用冲突检查。

## 注意

- `data/*.xlsx`、`data/*.csv`、`output/` 默认不提交 Git；`data/批次.csv` 为批次配置。
- 备注关键词配置：`remark_tags.json`（与 `remark_tags_previous*.json` 的历史版本区分）。
- 正式结果文件保护：`ABC_PROTECT_FORMAL=1` 时禁止覆盖 `output/匹配结果*.xlsx`。


## 自测（可选）

结果产生后，可用同一组路径做严格自测：

```powershell
C:\Users\kaopuai\PycharmProjects\WelcomeScreen\.venv\Scripts\python.exe -B selftest_new_schema.py --input-a <A.xlsx> --input-b <B.xlsx> --output <匹配结果.xlsx>
```

