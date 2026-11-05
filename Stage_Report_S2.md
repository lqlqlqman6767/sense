# Stage Report — S2 提前三态

日期：2026-11-05  
阶段：阶段 2（提前三态，Req 9–11、21.9）  
结论：**主链路完成；阶段 2 对比 0 变化；现有测试仅剩 vec_map 已知回归。请求确认后进入阶段 3。**

---

## 1. 代码改动

| 文件 | 改动 |
|---|---|
| `config.py` | 新增 `B_EARLY_IMPLICIT_NO_PROVINCES`、`B_EARLY_NORMAL_WORDS`、校验、风险标签“提前批未确认” |
| `normalizer.py` | 新增 `EARLY_UNKNOWN`、`b_early_flag`；`b_batch_chain` 只替换 early |
| `resolver.py` | `early_pref`、`early_unconfirmed`；early 接入 `compose_rank` |
| `preview_b_batch.py` | `unique_output_path`、`write_preview`、`province_distribution`、`main` |
| `rule_engine.py` | `risk_mask_flags` |
| `tests/test_batch_early.py` | 新增三态测试 |

A 侧批次链未改；B 的 `batch_name_std`、层次、段、批序保持旧值。

---

## 2. 提前标记分布

工具：

```text
tools/early_distribution.py
```

陕西 B 结果：

```text
旧=是、新≠是：0 行
```

分布表：

```text
output/_testtmp/B提前标记分布.csv
```

---

## 3. S2 输出

陕西：

```text
MATCH=4076
REVIEW=76
UNMATCH=263
```

辽宁：

```text
MATCH=3877
REVIEW=140
UNMATCH=210
```

阶段 2 对比 S1：

```text
陕西变化 0 条
辽宁变化 0 条
```

说明：当前默认启用列表为空，B 只写“本科批”由“否”变“未知”；由于 A 非提前时 early_pref 为 0，排序和结果未变化。

---

## 4. 测试

```text
1 failed
435 passed
0 errors
```

唯一失败：

```text
test_vec_map::test_property_vec_map_equals_scalar
```

`vec_map` NUL 真实回归，按要求保持。

`selftest_new_schema.py`：

```text
SELFTEST OK
ASHEET=4415，BSHEET=4257，匹配表=4076
```

---

## 5. 尚未完成

```text
tests/test_preview_b_batch_main.py 未新增
tools/acceptance_cases.py 未新增/未跑阶段 2 龙岩案例
```

预览 main 已实现，但未单独写 main 端到端测试。

---

## 6. 需要用户确认

```text
接受阶段 2 主链路并进入阶段 3？
还是先补预览 main 测试和 acceptance_cases？
```
