---
name: sci-figure-label-fix
description: Correct text, symbols and units on scientific figure labels, then lay the corrected text out in Chinese, English or a bilingual pair without covering the figure. Use when a case supplies a figure plus target labels and asks for accurate replacement text, a specific language version, or a readable layout for longer labels. Produces the edited image, a label check table, and a contract-shaped result.json.
---

# 科研绘图：文字修正与中英双语排版

## 这个 Skill 解决什么

输入是一张科研图 + 一组待改标签（旧文字、正确文字或中英对照、大致位置、字体要求），
输出是**只改了这些标签、其余像素一模一样的图**，外加标签核对表和 `result.json`。

适用：错别字、漏掉的科学符号、不规范的数值/单位写法、短标签换长标签、中文/英文/中英双语版本。
不适用：需要重新画图（换配色、换图形）、需要你自行翻译专业术语、需要补造实验数据。

**最重要的两条纪律**

1. **文字内容只能来自输入**。对照表给什么写什么；没有对照表就问，不要自己翻译、不要"顺手润色"。
2. **除了目标标签，一个像素都不许动**。所有改动必须在记录下来的 mask 内完成，并给出可核对的证据。

---

## S0｜先站到 Skill 目录，再读契约

平台把本 Skill 挂在 `/skills/weekly-skill`（入口副本在 `/app/submission/SKILL.md`），
而**工作目录是 `/app/work`**。下面所有命令里的 `scripts/…`、`assets/…` 都相对 Skill 根目录，
所以先定位并 `cd` 过去，否则会报 "No such file or directory"：

```bash
SKILL_DIR=/skills/weekly-skill
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "$(readlink -f /app/submission/SKILL.md)")" && pwd)"
cd "$SKILL_DIR" && pwd && ls scripts | head
```

`python3` 不在时用 `python`；两者都没有再走 S3 的 B 路径。
输入图不一定是 `/input/figure.png`，**以 `case.json` 的 `image` 字段为准**，脚本会自动解析。

```bash
cat /input/case.json          # 案例输入：图、标签、对照表、输出契约
cat task.md 2>/dev/null || cat /input/task.md 2>/dev/null
```

从 `case.json` 里确定四件事，缺一件就先想办法补齐，**不要凭想象补**：

| 要确定 | 常见字段名 | 缺了怎么办 |
|---|---|---|
| 图在哪 | `image` / `image_path` / `figure` / `input_image` | 在案例目录里找唯一的图片文件 |
| 标签是什么 | `labels` / `targets` / `edits` / `annotations` / `pairs` | 若给了 `task.md` 文字版，按其中逐条提取 |
| 要哪种语言 | `language` / `lang` / `target_language` / `languages` | 由标签里出现的中文字段推断，并在 result.json 注明是推断 |
| 要交什么 | `output_contract` / `output_contract.fields` / `required` | 见 `references/case-contract.md`，`result.json` 至少要 `case_id` |

`output_contract` 声明的**每一个字段都必须出现在 result.json 里**，字段名照抄，不要改名、不要漏。
`scripts/emit_result.py` 会自动按契约字段名生成，遇到它映射不上的字段会写 `null` 并在
`unfilled_fields` 里说明原因——这是有意的：宁可显式留空，也不要编一个值。

---

## S1｜盘点标签，锁定文字

先把输入归一化成一份计划文件，看清每个标签的旧文字、目标文字、语言字段：

```bash
python3 scripts/prepare_case.py /input/case.json /app/work/case_plan.json
cat /app/work/case_plan.json
```

要检查的点：

- `labels[].missing_language_fields` 非空 → 该标签缺少所需语言的文字。**不要自己翻译**：
  先用 `old_text` 的对应写法或图中的英文原文，并在 result.json 的 `limitations` 里写明缺哪个语言。
- `labels[].old_text` 与目标文字同时存在时，脚本会做"科学限定语"检查
  （`approximately`、`in vitro`、`相对于` 等）。**任何限定语都不许为了缩短文字而删掉**，
  单位、数值、上下标同样不许丢。命中的标签会在渲染记录里出现 `integrity_warning`。
- 语言版本严格按案例要求：要英文就只出英文，要中文就只出中文，要双语就两种都出。
  **不要因为题面是中文提问就擅自把英文图改成中文**，也不要额外多出一种语言。

符号与单位的写法交给 `scripts/text_rules.py` 统一处理（`normalize_symbols`），它只改"表示方式"：

| 常见错误 | 规范写法 | 说明 |
|---|---|---|
| `ug/mL`、`micro g` | `µg/mL` | U+00B5 微符号 |
| `37 deg`、`37 deg C`、`37º` | `37°C` | 度数符号 U+00B0，紧跟单位 C |
| `3-5 mM` | `3−5 mM` | 数值区间用减号 U+2212 |
| `10 x 3` | `10 × 3` | 乘号 U+00D7 |
| `5 mg / ml` | `5 mg/mL` | 数值与单位之间一个空格，单位内部无空格 |
| `IL-6` | `IL-6` | 名称里的连字符**不要**改成减号 |

---

## S2｜定位：能拿到坐标就用坐标，拿不到就用视觉

**情况 A：案例给了 `bbox` / `box` / `rect` / `region`（像素）或 `bbox_norm`（0–1 比例）。**
直接用，脚本会自动换算；`grew_for_fit` 会告诉你是否为了放下长文字扩了边界。

**情况 B：案例只给了文字描述（"左侧蓝色柱状图下方""图注第二行"）。**
这一步必须由你（有视觉的一方）来做，写一份 `overrides.json`，再交给脚本：

```bash
# 1) 先看清图：把图裁成若干块看清文字位置
IMG=$(python3 -c "import json;print(json.load(open('/input/case.json'))['image'])")
python3 scripts/crop_preview.py "$IMG" /app/work/prev --grid 3

# 2) 写坐标（像素，左上角起，x0,y0,x1,y1），宁可框大一点，不要切到字
cat > /app/work/overrides.json <<'JSON'
{
  "labels": [
    {"id": "L1", "bbox": [60, 540, 320, 600]},
    {"id": "L2", "bbox": [560, 540, 860, 600], "align": "left"}
  ]
}
JSON
```

- 坐标框要**完整包住旧文字**（含上下标、单位），四周留 2–4 px。
- 同一个标签内文字多行时，框住整块；脚本会在框内换行。
- 不要为了"好看"把框挪到别处，框的位置就是原标签的位置。

---

## S3｜渲染：默认走确定性合成，而不是重新生成整张图

### A 路径（默认，推荐）

**一条命令跑完 S1→S5**，产物直接落在 `/app/output`：

```bash
python3 scripts/run_case.py --case /input/case.json --out /app/output --work /app/work
# 已写好目测坐标时：
python3 scripts/run_case.py --case /input/case.json --out /app/output --work /app/work \
  --overrides /app/work/overrides.json
```

退出码：`0` 全部核对通过；`2` 部分/失败（看 `/app/work/run_summary.json` 的 `failures`）；
`1` 硬错误（图找不到等）。产物：`figure.png`（或契约指定的文件名）、`labels_check.json`、
`labels_check.md`、`result.json`。

需要单独重绘某一版时，再用底层命令：

```bash
python3 scripts/render_labels.py \
  --plan /app/work/case_plan.json \
  --out /app/output/figure.png \
  --overrides /app/work/overrides.json \
  --typography assets/typography.json
```

为什么默认这条路：文字是**逐字绘制**的，所以字符级一定准确；除 mask 外像素完全不变，
所以"不该改的图形和关系保持原样"是构造出来的，不是碰运气。扩散模型做不到这两点。

脚本会：按框内背景色擦除旧文字 → 按语言选字体 → 自动换行 → 自动缩字号 →
居中/左对齐摆放 → 中英双语时"中文在上、英文在下，英文略小" → 记录 mask 和每行文字框。

### B 路径（兜底）：确实需要重绘时才用生成模型

只在下列情况使用，并且必须在 result.json 里写 `render_path: "model_edit"`：

- 环境里没有 Pillow 且装不上（`python3 -c "import PIL"` 失败）；
- 目标文字压在复杂纹理/渐变上，色块擦除会明显露出补丁痕迹；
- 案例明确要求重绘风格（极少见）。

用法：把 `references/model-edit-prompt.md` 里的提示词填上"要保留什么/只改什么/文字原文"，
生成后**必须**回到 S4 做核对；核对不过就退回 A 路径或如实报 partial。

---

## S4｜校验：没有证据就不要说改好了

`run_case.py` 已经内置了这一步；只有在**单独重绘**或**手工改过图**之后才需要自己再跑一遍：

```bash
IMG=$(python3 -c "import json;print(json.load(open('/input/case.json'))['image'])")
python3 scripts/verify_edit.py \
  --original "$IMG" \
  --edited /app/output/figure.png \
  --record /app/output/figure.render.json \
  --plan /app/work/case_plan.json \
  --out /app/output/labels_check.json \
  --markdown /app/output/labels_check.md
```

`labels_check.json` 里这几项必须看懂：

| 字段 | 期望 | 不满足说明什么 |
|---|---|---|
| `structure.outside_mask_identical` | `1.0` | mask 外有像素被改动 → 立刻回退，缩小 mask 或减小扩边 |
| `structure.size_match` | `true` | 输出尺寸变了 → 不要缩放画布 |
| `labels[].checks.char_exact` | `true` | 画出来的字与要求不一致 |
| `labels[].checks.layout_fits` | `true` | 最小字号仍放不下 → 允许适度扩边（`grow_max`），或分更多行 |
| `labels[].checks.min_font_size` | `true` | 字号低于下限（默认 9 px）→ 宁可扩边也不要糊成一团 |
| `labels[].checks.inside_mask` | `true` | 文字溢出擦除区 → 扩 mask 后重跑 |
| `labels[].checks.language_zh/en` | `true` | 该语言没画出来 |
| `collisions` | `[]` | 两个标签的文字块重叠 → 调整框或字号 |

`passed=false` 时**不许**在 result.json 里写 `success`。按 `failures` 逐条修，修不动就写 `partial` 并说明。

---

## S5｜产出 result.json

`run_case.py` 已按 `output_contract` 写好 `/app/output/result.json`；只有在改过核对结果、
需要按同一份契约重出一遍时才用：

```bash
python3 scripts/emit_result.py \
  --plan /app/work/case_plan.json \
  --audit /app/output/labels_check.json \
  --image /app/output/figure.png \
  --out /app/output/result.json
```

- `case_id` 必须来自案例本身（没有就用案例文件名），**不许编**。
- 契约要求的字段名逐个照抄；`status` 只用 `success` / `partial` / `failed`，并与核对结果一致。
- 契约若点名了输出文件名（如 `edited_figure.png`），`run_case.py` 会同时产出并记在
  `contract_path_aliases`；`missing_required_paths` 必须为空。
- `result.json` 里还有 `image_sha256` 与 `image_size`（宽高像素），用来复核"评的是哪张图"。
- `limitations` 写真实限制（缺语言、框是目测的、字体缺失、贴图背景不均等）。
- 不要写入账号、口令、令牌、API Key——提交包里任何位置都不许出现。

---

## 排版规则（`assets/typography.json` 可覆盖）

| 规则 | 默认值 | 为什么 |
|---|---|---|
| 起始字号 | 框高的 0.62 倍 | 与旧文字视觉体量接近 |
| 最小字号 | 框高 0.16 倍且 ≥ 9 px | 再小就看不清，宁可扩边 |
| 行高 | 1.18 倍字号 | 中英文混排都不粘行 |
| 双语主次 | 中文为主，英文 0.88 倍 | 中文笔画密，等大时反而更挤 |
| 双语行距 | 主字号 0.14 倍 | 两行读起来是一块标签，不是两块 |
| 换行 | 中文逐字可断、英文按词断 | 英文不能断在词中间 |
| 禁则 | 行首不出现 `。，、；：！？）》」』` 等；行尾不出现 `（《「『` | 中文排版硬规则 |
| 对齐 | 居中（可 `left`/`right` 覆盖） | 与原图标签居中对齐感一致 |
| 扩边 | 最多 0.45 倍，且只在放不下时 | 长标签需要空间，但不能挤占别的内容 |

**永不做的事**：为了塞下文字而缩小到看不清、删字、丢单位、丢限定语、把中英文挤成一行重叠。

---

## 预算与失败语义

- 参考预算：64 次模型请求 / 900 秒 / 单次响应 ≤16384 tokens。A 路径是纯 CPU + 本地脚本，
  通常只花几次请求：**先跑脚本，再让模型看结果**，不要让模型逐像素猜坐标。
- 一次跑不通的排查顺序见 `references/troubleshooting.md`。
- 诚实优先：脚本跑失败、字体缺失、只改了一半、框是目测的——全部写进 `limitations` 与 `status`。
  宁可得 `partial`，也不要报一个假的 `success`。

---

## 命令速查

```bash
cd /skills/weekly-skill          # S0：先站到 Skill 目录
IMG=$(python3 -c "import json;print(json.load(open('/input/case.json'))['image'])")

# 默认路径：一条命令跑完 S1–S5
python3 scripts/run_case.py --case /input/case.json --out /app/output --work /app/work

python3 scripts/prepare_case.py  /input/case.json /app/work/case_plan.json   # 只看归一化结果
python3 scripts/crop_preview.py  "$IMG" /app/work/prev --grid 3               # 目测定框
python3 scripts/render_labels.py --plan /app/work/case_plan.json --out /app/output/figure.png \
                                 --overrides /app/work/overrides.json --typography assets/typography.json
python3 scripts/verify_edit.py   --original "$IMG" --edited /app/output/figure.png \
                                 --record /app/output/figure.render.json --plan /app/work/case_plan.json
python3 scripts/emit_result.py   --plan /app/work/case_plan.json --audit /app/output/labels_check.json \
                                 --image /app/output/figure.png --out /app/output/result.json
python3 tests/selftest.py        # 22 项自测，不需要联网、不需要官方数据
```

文件分工：

| 文件 | 作用 |
|---|---|
| `scripts/prepare_case.py` | 把各种写法的 case.json 归一成计划 |
| `scripts/layout.py` | 换行、缩字号、双语堆叠、定位（纯函数，可单测） |
| `scripts/text_rules.py` | 符号/单位规范化 + 限定语完整性检查 |
| `scripts/render_labels.py` | 擦除 + 重绘，输出 mask 记录 |
| `scripts/verify_edit.py` | 像素保真 + 字号 + 语言 + 碰撞核对 |
| `scripts/emit_result.py` | 按 output_contract 生成 result.json |
| `scripts/run_case.py` | 一次跑完全流程，返回 0/2/1 |
| `scripts/crop_preview.py` | 放大裁块，便于目测定位 |
| `assets/typography.json` | 排版参数 |
| `references/*` | 契约、规则、排错、模型提示词 |
