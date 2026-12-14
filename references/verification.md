# 核对：这些数字分别在证明什么

`labels_check.json` 不是"跑完了"的收据，是**可复核的证据**。下面每项都说明它在证什么、
不满足时意味着什么、怎么修。

## 1. `structure.outside_mask_identical`

```
1.0  = mask 之外每个像素都与原图逐字节相同
```

这一项直接对应评分维度「不该改的图形和关系是否保持原样」。计算方式：读入原图与输出图，
把 record 里记录的每个 mask 涂成"忽略"，逐像素比较 RGB。

- `1.0`：除标签区域外没有任何变化 —— 结构、颜色、箭头、坐标轴、图例全部原样。
- `< 1.0`：`changed_pixels` 会告诉你差多少。常见原因：
  - 文字画到了 mask 外 → 扩展 mask（脚本已按墨迹 bbox 自动扩，若仍差说明 drawn_boxes 估计有误）；
  - 输出图被缩放/重新编码成了别的尺寸 → `size_match` 会是 `false`，不要缩放画布；
  - 同一张画布上别处被顺手改了。

## 2. `labels[].checks.char_exact`

画出来的字符串（经过规范化）是否等于要求的字符串。因为文字是脚本逐字绘制，
这一项正常情况下恒为 `true`；为 `false` 说明准备阶段的文字选择出了问题（选错语言字段、被别的字段覆盖）。

## 3. `labels[].checks.layout_fits` 与 `min_font_size`

- `layout_fits=false`：最小字号仍放不下。这不是"排版不好看"，是**一定会溢出或被裁**。
  处理顺序：① 允许多一行；② 用 `grow_max` 扩边；③ 降低该标签的 `min_size_ratio`（不推荐）。
- `min_font_size=false`：字号低于 9 px 或低于框高的 16%。宁可扩边，也不要交一张看不清的图。

## 4. `labels[].checks.language_zh` / `language_en`

要求的中文/英文是否真的出现在画出来的文字里（按字符集判断，不看语义）。
- 单标签缺一种语言 → 记为 `warnings`，`status` 降为 `partial`（有些标签本身是语言中立的）。
- **所有**标签都缺某个必需语言 → `failures`，`passed=false`（交付的语言版本根本不对）。

## 5. `labels[].checks.inside_mask`

文字框是否落在擦除区之内。落不进去意味着字压在原图内容上且没被清理，观感与保真都会出问题。

## 6. `collisions`

两个标签的文字块是否重叠。重叠会让评审无法判断哪段文字属于哪个对象。

## 7. `warnings` 与 `failures` 的分工

| | 含义 | 对 status 的影响 |
|---|---|---|
| `failures` | 硬伤：读不出、尺寸变了、文字不精确、放不下、语言整体缺失 | `passed=false` → `partial`/`failed` |
| `warnings` | 需要说明但不致命的：个别标签缺语言、扩边吃掉了别的墨迹 | `passed` 可为 `true`，但 status 降级并写进 `limitations` |

## 8. 不许做的事

- 不许为了让 `passed` 变 `true` 而删掉检查项或放宽阈值；
- 不许在 result.json 写 `success` 而 `verification.passed` 是 `false`；
- 不许把"目测的框"写成"案例给定的框"。
