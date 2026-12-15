# SUBMISSION

本题作品：`sci-figure-label-fix` —— 科研图标签的文字修正与中英双语排版 Skill。

---

## 好任务

**适用对象与场景**：科研配图中的文字标签需要修字或换语言版本的场合——错别字、漏掉的科学符号、
不规范的数值/单位写法（`ug/mL`、`37 deg`、`3-5 mM`）、短标签换成长标签、以及要出中文 / 英文 /
中英双语版本。典型使用者是写过图、但没时间逐张核对标签排版的科研人员，或替他们处理图稿的 AI Agent。

**典型输入**：一张原始配图；一组待改标签，每条给出旧文字、正确的替换文字或已确认的中英对照、以及
标签所在位置（像素框或文字描述）；案例要求的输出语言版本；可选字体要求。对应平台契约里的
`/input/case.json` 与 `task.md`。

**期望产出**：与原图同尺寸、**只改了这些标签**的新图；一份逐标签的核对结果（改了哪条、字号、是否适配、
是否越界）；一份满足案例 `output_contract` 的 `result.json`。

**明确不处理**：
- 不重新绘制图形本身（换图形、换配色、重排坐标轴）；
- 不自行翻译专业术语——对照表没给的，不猜；
- 不为排版好看而删减限定语（`approximately`、`in vitro`、`相对于`）、单位或数值；
- 不因为题面用中文提问就把要求英文的图改成中文；
- 不生成案例未要求的额外语言版本。

**为什么值得做**：这类工作量小但极易出错，且错在细节上——单位大小写差一个字母、微符号写成 `u`、
数值区间用连字符、双语标签挤成一团糊住柱子。这些错误人眼容易漏、评审一眼能看出，而修正它们恰好是
**可程序化**的：文字是给定的，位置是给定的，难的是"改得准"且"别的地方一点没动"。把这件事固化成
Skill，比每次让模型即兴发挥可靠得多。

---

## 好作品

### 设计取舍：默认不重新生成整张图

主流做法是让生图模型"看着改"。它对文字几乎必然出错——扩散模型无法保证逐字符正确，还会顺手改动
非目标区域。所以本 Skill 的主路径是**确定性合成**：擦掉目标标签那几十个像素，用真实字体重绘正确文字。
两个直接后果：

- 文字**逐字符**准确（是绘制出来的，不是"生成得像"）；
- mask 之外的像素**逐字节不变**，并且这个事实被核对脚本验证、写进结果里可复核。

生图模型只作为兜底路径（环境缺 Pillow、标签压在复杂纹理上、案例要求重绘风格），且必须在
`result.json` 里如实标注 `render_path: "model_edit"`。

### 文件分工

| 文件 | 职责 |
|---|---|
| `SKILL.md` | 入口。S0 读契约 → S1 盘点标签 → S2 定位 → S3 渲染 → S4 校验 → S5 出 result.json |
| `scripts/prepare_case.py` | 把各种写法的 `case.json` 归一成 `case_plan.json`；认不出的写法逐条记进 `assumptions` |
| `scripts/layout.py` | 换行、缩字号、双语堆叠、框内定位；纯函数，无 Pillow 依赖，可单测 |
| `scripts/text_rules.py` | 符号/单位规范化 + 科学限定语完整性检查 |
| `scripts/render_labels.py` | 擦除旧文字 + 重绘新文字；输出 mask 与每行文字框 |
| `scripts/verify_edit.py` | 像素保真、字号下限、语言覆盖、碰撞、越界核对 |
| `scripts/emit_result.py` | 按 `output_contract` 的字段名生成 `result.json` |
| `scripts/run_case.py` | 一次跑完全流程，退出码 0/2/1 |
| `scripts/crop_preview.py` | 把图切块放大，供有视觉的 Agent 目测定位 |
| `assets/typography.json` | 排版参数（字号比例、行高、双语主次、扩边上限） |
| `references/*` | 契约容忍表、排版规则、符号表、核对项含义、排错表、模型提示词 |

### 主要步骤与判断规则

1. **先定契约再动手**：语言版本、标签、图、`output_contract` 四件事缺一件就先补齐，不凭想象补。
   `output_contract` 声明的字段必须逐个出现在 `result.json` 里，字段名照抄。
2. **文字只来自输入**：对照表给什么写什么；缺某种语言时记为 warning 并降级为 `partial`，**不自行翻译**。
3. **定位两条路**：案例给了框就直接用；只给了位置描述，就由 Agent 看图写 `overrides.json`
   （`crop_preview.py` 提供带坐标的放大块）。分工明确：视觉的事交给视觉，像素的事交给脚本。
4. **排版固定规则**：起始字号 = 框高 0.62 倍，放不下逐像素缩小到下限（框高 16% 且 ≥9px），
   仍放不下才扩边（≤45%）；中英双语时中文在上、英文 0.88 倍在下，两行间距 0.18 倍主字号；
   中文换行遵守禁则（行首不出现 `。，、；：！？）》」』`，行尾不出现 `（《「『`）。
5. **校验不通过就不许说成功**：`outside_mask_identical` 必须为 1.0、字号不低于下限、语言覆盖不为零、
   标签之间不重叠；任何一条不过，`status` 就不能是 `success`。核对结果里 `failures`（硬伤）与
   `warnings`（需说明但致命）分开，前者决定 `passed`，后者决定是否降级。

### 怎么调用、怎么复用

```bash
cd /skills/weekly-skill          # S0：先站到 Skill 目录
python3 scripts/run_case.py --case /input/case.json --out /app/output --work /app/work
# 需要目测定框时：
python3 scripts/crop_preview.py "$IMG" /app/work/prev --grid 3
#   → 写 /app/work/overrides.json，再 --overrides 重跑
```

换新案例不需要改代码：案例字段换了名字由 `prepare_case.py` 的别名表吸收；字体/字号风格由
`assets/typography.json` 调；单个标签的特殊要求写进 `overrides.json` 的该标签项。
`references/case-contract.md` 列出了全部已认得的字段别名，遇到新写法按同一张表追加即可。

---

## 好效果

只列**实际跑过**的验证，不含任何基准分数或未做过的检查。

### 1. 自测套件：22 项，全绿

`python3 tests/selftest.py` → `Ran 22 tests ... OK`（退出码 0）。覆盖：

- 文字规则 4 项：微符号/度符号转换、`3-5` → `3−5` 但 `IL-6` 的连字符保持、限定语被删时的检出、残留问题告警；
- 排版 5 项：按宽换行、中文禁则（行首无收尾标点）、放不下时缩小而不是溢出、双语主字号大于次字号、框内居中定位；
- 语言解析 3 项：`zh` / `中文` / `English` 各自映射对；`中文/英文`、`zh+en`、`zh_CN+en_US`、`中英对照`、
  `bilingual` 都判为双语；语言列表 `["Chinese","en-US"]` 归一成 `zh`+`en`；
- 流水线 5 项：英文案例通过且 `outside_mask_identical=1.0`、双语案例画出两行且主行是中文、
  两次运行产物**逐字节相同**（用 `SOURCE_DATE_EPOCH` 固定时钟）、缺坐标时如实报 `failed` 而不是瞎猜一个框、
  契约里写文件名时会核对文件是否存在且**真的把 `edited_figure.png` 产出来**。
- 输入兜底 1 项：`case.json` 没写 `image` 字段时，采用案例目录里唯一的图片，并在
  `limitations` 里写明这是推断。
- 坐标写法 1 项：显式给出 `bbox_xywh`（x,y,w,h）时换算成两个角点，普通四数框不受影响。
- 度符号 2 项：`37 deg C` → `37°C`（C 紧跟度符号）、`45 deg` → `45°`；`˚`（U+02DA）也会被 lint 告警。

### 2. 双语排版的实际效果（自造样例，900×620）

三条标签（一条英文改错字、两条中英双语换长标签），实际产出核对结果：

```
status: partial（因 L1 在双语案例里没有中文文本，如实降级并写明原因）
rendered: 3 / 3
outside_mask_identical: 1.0     # mask 外 532,240 个像素全部未变
labels_check.json passed: true
```

人工目检输出图：中文在上、英文在下，字号有主次，长标签自动缩到框内，非目标图形（两根柱子、
连线、三角形）位置与颜色均未变。首轮曾出现中文渲染成方框（拉丁字体缺 CJK 字形），
已改为**按行内文字的脚本逐行选字体**后修复，并保留在 `references/troubleshooting.md` 里。

### 3. 两条定位路径都验过

- 案例给框：直接渲染，一次通过；
- 案例不给框：首次运行如实返回 `failed`（原因 `no bounding box given`），补写 `overrides.json`
  后再跑返回 `success`，`missing_required_paths` 为空。

### 4. 仍会失败或有限制的场景

- **擦除痕迹**：标签压在渐变、纹理或照片上时，用背景中位色填框会留下可见补丁。
  渲染记录会给出 `extra_cleared_ink` 与 `mask_note`，但本 Skill 没有 inpaint，这种情况要么改走
  B 路径，要么在 `limitations` 里说明。
- **目测框的误差**：不给坐标的案例依赖 Agent 看图定框，框偏了会切字或擦到邻近图形。目前只能靠
  `crop_preview.py` 放大复核，没有自动纠偏。
- **字体可得性**：运行环境若没有任何中文字体，中文仍会变方框。脚本会记录实际使用的字体路径，
  但这属于环境缺陷，不是 Skill 能补的。字体查找已从"只认固定路径"扩展为"扫描字体目录 + 用
  `中` 字形探测"，能认出发行版里改了名的 CJK 字体，但**没有字体时仍然无解**。
- **旋转/弧形标签**：只做水平排版，不支持沿曲线或任意角度排文字。
- **上标下标**：按普通字符绘制，不做真正的上下标排版（`CO₂` 用 Unicode 下标字符时正常，
  用 `CO2` + 排版算法时不会自动下沉）。
- **官方 4 个测试案例未能在本机取得**：本题数据集经 `wenyon` 分发，本机 wenyon 客户端被系统应用
  控制策略拦截、CLI 的子进程管道被沙箱禁止，因此**没有**用官方案例验证过，也不对官方评测分数作
  任何声称；上述验证均基于自造样例。

### 5. 运行位置：技能目录 ≠ 工作目录

平台把 Skill 挂在 `/skills/weekly-skill`，而工作目录是 `/app/work`；原先所有命令都写成
`python scripts/run_case.py`，在他机上会直接 "No such file or directory"。SKILL.md 现在先
`cd "$SKILL_DIR"`（找不到就退回 `/app/submission/SKILL.md` 所在目录），并把
`run_case.py` 一条命令跑完全流程作为默认路径。

本机按这个布局做过一次模拟：Skill 放在 `…/skills/weekly-skill`，案例放在 `…/input/`，
工作目录 `…/app/work`，输出 `…/app/output`；从工作目录调用 Skill 里的 `scripts/run_case.py`，
三个中英双语标签全部渲染（`rendered 3/3`）、`outside_mask_identical=1.0`，
契约点名的 `edited_figure.png` 与 `result.json` 都产出、`missing_required_paths` 为空。
**没有在真实 Harbor 容器里复现过**（本机拿不到该容器）。
