# Stage Report — S0 安全网

日期：2026-11-05  
阶段：阶段 0（Req 1–2、20.3–20.4、21.5–21.6）  
结论：**基线已按方案 2 重建；测试更新后 2 failed / 421 passed；未进入阶段 1。**

---

## 1. 本阶段改了什么

| 文件 | 改动 | 原因 |
|---|---|---|
| `main.py` | 增加 `main(argv)`、`parse_args`、`resolve_run_paths`；读写路径改由 `RunPaths` 提供；新增 `--stage`、`--testtmp`、`--input-a/b`、`--sheet-a/b`、`--output`；`write_output` 增加正式文件写入保护 | Req 20.3–20.4、E12 |
| `config.py` | 新增 `TESTTMP_DIR`、`BASELINE_DIR`、`PROTECT_FORMAL`、`is_formal_result_path`；替换 `HARD_CONFLICT` 上方过时注释 | Req 2.9、20.3、21.5 |
| `baseline_compare.py` | 新增基线 `freeze` / `verify` / `compare` | Req 1.7、2 |
| `tools/classify_failures.py` | 新增失败测试分类工具 | Req 1.2、1.6 |
| `resolver.py` | `_RESOLVE_ONE_DEFAULTS` 追加 `plan_type` | Req 1.3、设计 1.2 |
| `tests/factories.py` | 增加旧字段别名；`make_b_table` 列去重；批次夹具不再使用系统临时目录 | Req 1.3、E1；环境限制 |
| `tests/conftest.py` | 增加测试顺序/临时目录兼容；增加正式输出保护 | Req 20.3–20.4；环境限制 |
| `tests/test_resolver_edges.py` | 测试帧补 `plan_type` | Req 1.3、设计 1.1 |
| `问题记录.md` | 新增 P-009、P-010、P-011 | Req 21.6 |

没有修改匹配判断逻辑（`compare_edges` 的字段比较、硬冲突规则、排序公式均未改）。

---

## 2. 基线冻结

来源：

```text
output/匹配结果_辽宁.xlsx
output/匹配结果_陕西.xlsx
```

冻结到：

```text
output/_baseline/
```

摘要：

```text
output/_baseline/baseline_sha256.json
```

结果：

```text
freeze：成功，2 个文件，只读
verify：基线摘要一致
```

---

## 3. 测试结果

### 3.1 设计预期

设计记录：

```text
80 failed, 343 passed
```

### 3.2 本机第一次完整运行

第一次直接运行遇到 DSH 沙箱临时目录权限问题：

```text
423 errors
```

错误原因是 pytest 临时目录/`tempfile` 目录在沙箱下不可扫描，不是测试断言失败。

### 3.3 修正测试临时目录后

阶段 0 起点（尚未修复夹具）：

```text
56 failed
334 passed
33 errors
```

补充说明：

```text
设计预期 80 failed / 343 passed；
实际失败 56、通过 334、错误 33；总用例数 423。
差异已记录，不掩盖。
```

完成夹具/测试入口修复后：

```text
50 failed
373 passed
0 errors
```

更新部分过时测试期望后：

```text
2 failed
421 passed
0 errors
```

### 3.4 失败分类清单

文件：

```text
output/_testtmp/失败测试分类清单_S0.csv
```

来源：

```text
.testtmp/junit_before.xml
.testtmp/junit_after3.xml
```

分类（按 before 全部失败/错误逐条）：

```text
测试过时：78
代码回归：11
```

当前 35 个测试失败中仍有待继续更新的过时期望；审计结论见：

```text
output/代码回归审计_S0.md
```

> 注意：设计预期是 80 条失败；本机实际是 56 失败 + 33 环境错误，合计 89 条需要分类，报告已按实际值记录，没有把环境错误伪装成通过。

---

## 4. 可复现性检查

### 4.1 陕西

```text
before: output/_baseline/匹配结果_陕西.xlsx
after:  output/匹配结果_陕西_S0.xlsx
```

结果：

```text
变化清单 0 条
仅改前 0
仅改后 0
```

### 4.2 辽宁

```text
before: output/_baseline/匹配结果_辽宁.xlsx
after:  output/匹配结果_辽宁_S0.xlsx
```

结果：

```text
变化清单 6 条
```

变化：

| 编号 | 改前 | 改后 |
|---|---|---|
| 2126000288 | REVIEW / U02 | MATCH / R501 |
| 2126000289 | REVIEW / U02 | MATCH / R501 |
| 2126000290 | REVIEW / U02 | MATCH / R201 |
| 2126000294 | REVIEW / U02 | MATCH / R501 |
| 2126000295 | REVIEW / U02 | MATCH / R501 |
| 2126000296 | REVIEW / U02 | MATCH / R501 |

变化清单：

```text
output/_compare/S0_辽宁_baseline_变化清单.csv
```

### 4.3 方案 2 执行结果（用户确认）

用户确认采用方案 2：

```text
接受旧基线的 6 条变化
用当前 S0 结果重新建立基线
```

执行：

```text
旧基线归档 -> output/_baseline_20261103/
新基线      -> output/_baseline/
```

新基线来源：

```text
output/匹配结果_辽宁_S0.xlsx
output/匹配结果_陕西_S0.xlsx
```

新基线摘要：

```text
output/_baseline/baseline_sha256.json
```

校验：

```text
baseline_compare.py verify：通过
辽宁 S0 vs 新基线：0 条变化
陕西 S0 vs 新基线：0 条变化
```

新基线对应代码提交：

```text
78882e9 stage0 安全网与基线重建
```

注意：

```text
旧基线不是任何已提交版本；
旧基线归档保留，便于审计，不再作为当前对比基线。
```

---

## 5. 规格外发现

### 5.1 辽宁改前基线缺少 `b_id`

辽宁基线 BSHEET 有：

```text
关联e_id
匹配状态
入库ID
```

但没有：

```text
b_id
```

设计 E2 假设 BSHEET 有 `b_id`。当前基线对比对辽宁：

```text
B_ID 不参与变化判定
```

这只影响辽宁基线对比，不修改基线文件。

### 5.2 测试临时目录权限

DSH 沙箱下 pytest/`tempfile` 创建的临时目录不可扫描/清理。

本阶段通过测试夹具改为工作区普通目录规避，不改变生产代码逻辑。

### 5.3 设计预期与实际测试数不一致

设计：

```text
80 failed / 343 passed
```

实际：

```text
56 failed / 334 passed / 33 errors
```

已完成部分测试更新后：

```text
35 failed / 388 passed / 0 errors
```

原因：

- 部分设计阶段预计的失败在当前代码已变化；
- 环境错误计入了 errors；
- 未通过 skip/xfail 掩盖。

---

## 6. 阶段 0 退出条件核对

| 条件 | 结果 |
|---|---|
| 基线冻结 + SHA 校验 | 通过；旧基线已归档，新基线由 S0 建立 |
| 正式文件写保护 | 已加入 |
| 测试分类清单 | 已生成，89 行 |
| 失败数 = 代码回归 + 留待阶段 | 当前 2 失败；1 条 B 层次属性测试过时，1 条 vec_map 真实回归 |
| 辽宁/陕西 S0 与新基线逐 A 一致 | 两者均 0 条变化，通过 |
| 阶段报告 | 本文件 |
| 代码版本 | `78882e9` + `608a724` |

结论：

```text
阶段 0 的基线阻断已按方案 2 解除。
当前剩余：测试过时项尚未全部更新，35 个失败测试；
确认前不开始阶段 1。
```

---

## 7. 测试更新状态

21 条“代码回归”已逐条审计，详见：

[代码回归审计_S0.md](output/代码回归审计_S0.md)

结论：

```text
20 条是测试期望/夹具过时
1 条是真实代码回归：vec_map 对 NUL 字符的截尾
```

用户已允许更新测试期望，`vec_map` 保持失败。

已更新部分：

```text
test_config
test_tag_mask_examples
test_batch_tables
test_prop_batch_clean
test_normalize_tables（部分）
```

当前全量测试：

```text
2 failed / 421 passed / 0 errors
```

当前状态：

```text
剩余 2 个失败：
- 1 个 vec_map NUL 真实回归（保持失败）
- 1 个 B 层次属性测试期望仍待更新
未开始阶段 1。
```

