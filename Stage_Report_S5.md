# Stage Report — S5 多拒绝基线

日期：2026-11-06  
阶段：阶段 5（补救阶段接入共用检查，先做只读审计）

## 1. 工具

新增：

```text
tools/stage5_overreject.py
```

使用只记录、不拒绝的 guard：

```python
audit(stage, A_std, B_std, a_pos, b_pos)
```

记录：

```text
阶段
a_pos
b_pos
check_pair(...).unreleased
```

## 2. 审计结果

### 陕西

```text
review_fallback: 0
review_second: 4
last_pair: 0
合计: 4
```

### 辽宁

```text
review_fallback: 0
review_second: 34
last_pair: 5
合计: 39
```

## 3. 说明

本次审计只记录共用检查会拒绝的配对，没有修改任何补救阶段结果。

主要多拒绝集中在：

```text
review_second
```

辽宁另有 5 条 `last_pair` 会被拒绝。

`review_fallback` 两省均为 0。

## 4. 当前状态

```text
三个补救函数的 guard 调用：已接入
remedy_guard 默认 None：生产行为不变
多拒绝基线：已取得
阶段 5：未关闭
```

下一步：

```text
1. 决定是否将 default_guard 设为默认
2. 统计拒绝明细
3. 评估多拒绝是否改变结果
```

---

## 5. 默认 guard 接入

三个补救函数在 guard=None 时已改用 conflict_check.default_guard。

测试：

`	ext
1 failed / 441 passed
`

唯一失败仍是 vec_map NUL。

S5 对比 S3：

`	ext
陕西变化 0 条
辽宁变化 26 条
`

多拒绝基线：陕西 4、辽宁 39；实际默认 guard 落地后辽宁 26 条发生变化。
