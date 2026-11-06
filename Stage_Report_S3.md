# Stage Report — S3 关键词组/去引号/泛化/性别

日期：2026-11-05  
阶段：阶段 3（Req 12–16）  
结论：**关键词组、去引号、泛化、性别已接入；弱冲突、诊断 CSV、韩山验收尚未完成。未进入阶段 4。**

---

## 1. 配置

`remark_tags.json`：

```text
tags=598
groups:
  协同模式：2+2, 4+0
  合作学校：四个“与XX协同培养”标签
  教师专项定向地区：惠来、潮阳、揭西、南澳、始兴、南雄
generic: 5+3
gender: male=男, female=女
```

备份：

```text
remark_tags_previous_587.json
```

---

## 2. 已完成

### 去引号 / 泛化

- `strip_quotes`
- `tag_mask` 去引号后匹配
- `TagExtras`、`get_tag_extras`、`mask_text`

### 关键词组

- 同组双方都有且无交集 → 硬冲突
- 冲突名 `关键词组:<组名>`

### 性别

- `A_GENDER_COLUMN`、`B_GENDER_COLUMN`
- `GENDER_A_MAP`
- `norm_gender_a` / `norm_gender_b` / `gender_from_tags`
- A/B 标准化 `gender` 列
- `resolver` 性别硬冲突、`gender_match` 排序位
- B 空性别回退备注标签

### 测试

- `tests/test_gender.py`

---

## 3. 结果

### 陕西 S3

```text
MATCH=4076
REVIEW=76
UNMATCH=263
```

阶段 3 对比 S2：变化 8 条。

### 辽宁 S3

```text
MATCH=3877
REVIEW=140
UNMATCH=210
```

阶段 3 对比 S2：变化 0 条。

辽宁 B 没有 `招生性别`，走备注回退；陕西有少量非空值触发变化。

---

## 4. 测试

```text
1 failed
437 passed
0 errors
```

唯一失败：

```text
test_vec_map::test_property_vec_map_equals_scalar
```

`vec_map` 已知真实回归，按要求保持。

---

## 5. 尚未完成

```text
1. global_check 弱冲突统计
2. diagnostics.py 关键词组冲突 CSV（已接线）
3. main.print_stats 弱冲突统计
6. 韩山学院阶段 3 验收
7. tests/test_weak_conflict.py
8. tools/acceptance_cases.py --stage 3
```

---

## 6. 结论

```text
关键词组 / 去引号 / 泛化 / 性别：已接入
弱冲突核心已接入；统计/诊断/验收未完成
阶段 3 不能宣称完成
```

下一步继续弱冲突和韩山验收。

---

## 7. 补充：组检查与韩山运行

工具：

```text
tools/check_remark_groups.py
```

结果：

```text
groups OK: 协同模式=2, 合作学校=4, 教师专项定向地区=6
```

韩山学院运行：

```text
main.py --stage 3
  --input-a data/韩山师范学院.xlsx --sheet-a A
  --input-b data/韩山师范学院.xlsx --sheet-b B
```

结果：

```text
MATCH=19
UNMATCH=2
REVIEW=0
弱冲突 reason_desc=0
```

韩山案例没有触发弱冲突 REVIEW 是正常结果，不要求它必须触发；该案例只用于验证不误判。

仍缺：

```text
global_check 弱冲突统计
main.print_stats 弱冲突统计行
diagnostics.py 关键词组冲突 CSV（已接线）
```

