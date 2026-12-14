# 案例契约：字段容忍表与 result.json 形状

平台每个案例的 `case.json` 写法可能不同。本文件说明 Skill 认得哪些写法、认不出时怎么办。

## 1. 顶层字段

| 语义 | 冗余字段名（按优先级） |
|---|---|
| 案例 ID | `case_id`, `caseId`, `id`, `case`, `case_name`, `name` |
| 语言版本 | `language`, `lang`, `target_language`, `output_language`, `language_version`, `languages` |
| 输入图 | `image`, `image_path`, `input_image`, `figure`, `figure_path`, `source_image`, `original_image` |
| 标签列表 | `labels`, `targets`, `edits`, `annotations`, `items`, `replacements`, `pairs` |
| 输出契约 | `output_contract`, `outputContract`, `contract`, `outputs_contract` |
| 字体要求 | `font`, `font_requirement`, `typography`, `fonts` |

标签列表也可能嵌在 `input` / `task` / `data` / `spec` / `request` 下面，脚本会向下找一层。

## 2. 单个标签的字段

| 语义 | 冗余字段名 |
|---|---|
| id | `id`, `label_id`, `name`, `key` |
| 旧文字 | `old`, `from`, `original`, `source_text`, `text`, `current`, `replace_from`, `wrong`, `before` |
| 新文字 | `new`, `to`, `replacement`, `target_text`, `correct`, `replace_to`, `corrected`, `after` |
| 中文 | `zh`, `chinese`, `cn`, `text_zh`, `zh_CN`, `中文` |
| 英文 | `en`, `english`, `text_en`, `en_US`, `英文` |
| 像素框 | `bbox`, `box`, `rect`, `area`, `region`, `bounds`, `xyxy`，形如 `[x0,y0,x1,y1]` 或 `{x0,y0,x1,y1}` |
| 比例框 | `bbox_norm`, `box_norm`, `rect_norm`，`[x0,y0,x1,y1]` 且每个值在 0–1 |
| 位置描述 | `anchor`, `position`, `location`, `at`, `placement` |
| 样式 | `style`, `font`, `typography`（可含 `size_ratio`、`align`、`fill`、`font_family`） |

## 3. 语言版本的判定

| `language` 取值 | 处理 |
|---|---|
| `"zh"` / `"chinese"` / `"中文"` / `"cn"` | 只出中文 |
| `"en"` / `"english"` / `"英文"` | 只出英文 |
| `"zh+en"` / `"bilingual"` / `"双语"` / 同时含 zh 与 en | 中文在上、英文在下 |
| 缺失 | 由标签里是否有中文字段推断，并在 result.json 记 `assumptions` |

**不改写语言**：案例要英文就不得输出中文，题面用中文提问不是改语言的理由。

## 4. output_contract 的三种形状

```jsonc
// A. 字段说明映射
{"fields": {"image": "edited figure", "labels": "label check", "case_id": "id"}}

// B. 必填清单
{"required": ["image", "labels", "case_id", "status"]}

// C. 裸列表
["image", "labels", "case_id", "status"]
```

`required` 里如果出现**文件名**（`figure.png`、`labels_check.json` 等），脚本会检查这些文件是否真的
存在，并在 `result.json.missing_required_paths` 里列出缺的。

## 5. result.json 的形状

必含：

```json
{
  "case_id": "案例给的 id，不许编",
  "status": "success | partial | failed",
  "image": "/app/output/figure.png",
  "labels": [ /* 每个标签的核对结果 */ ],
  "languages": ["zh", "en"],
  "render_path": "deterministic_composite | model_edit",
  "verification": {"passed": true, "outside_mask_identical": 1.0, "failures": []},
  "limitations": ["真实限制，逐条写"],
  "unfilled_fields": [{"field": "...", "reason": "..."}]
}
```

契约声明的字段会被逐个填进去，字段名**原样照抄**。映射不上的字段写 `null` 并进
`unfilled_fields`——显式留空优于编造。

## 6. 状态语义（不许美化）

| status | 什么时候用 |
|---|---|
| `success` | 全部标签渲染成功、核对 `passed=true`、所需语言齐全 |
| `partial` | 有标签没渲染、某语言缺失、最小字号放不下、核对有失败项 |
| `failed` | 一个标签都没渲染出来（例如没有坐标且也没提供 overrides） |

`run_case.py` 会把 `partial` 作为退出码 `2` 返回，方便上层判断。
