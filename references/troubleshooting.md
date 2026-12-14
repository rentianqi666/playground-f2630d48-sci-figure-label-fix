# 排错表

按顺序排查，不要跳步。

## A. 起不来

| 现象 | 原因 | 处理 |
|---|---|---|
| `input image not found: None` | case.json 里没有图字段，或路径是相对路径且不在常见位置 | 用 `--image /path/to/figure.png` 显式指定 |
| `Pillow is required for the deterministic render path` | 运行环境没有 Pillow | 先 `python3 -m pip install --quiet pillow`；装不上就改走 B 路径（`references/model-edit-prompt.md`）并在 result.json 写 `render_path: "model_edit"` |
| `no writable temp directory found`（仅自测） | 受限沙箱下 `tempfile.mkdtemp` 建的目录不能再用 | 设 `SKILL_SELFTEST_DIR` 指向可写目录 |
| 字体全是方框 `□□□` | 用拉丁字体画了中文 | 已按行内文字脚本自动选字体；若仍出现，说明系统没有中文字体，把 `assets/typography.json` 的 `font_family` 指向实际可用的中文字体路径，并在 limitations 注明 |

## B. 跑通了但不对

| 现象 | 看哪里 | 处理 |
|---|---|---|
| `labels: unresolved_box` | 案例只给了位置描述 | 按 SKILL.md S2 目测写 `overrides.json`，再 `--overrides` 重跑 |
| `labels: unresolved_text` | 该标签缺所需语言的文字 | 不要自己翻译；用旧的对应写法或图中原有英文，并写进 limitations |
| `char_exact=false` | 准备阶段选错了字段 | 检查 `case_plan.json` 里该标签的 `zh_text`/`en_text`/`new_text` |
| `layout_fits=false` | 长标签放不进原框 | 提高该标签的 `grow_max`，或允许更多行，或缩小 `size_ratio` 起点 |
| `outside_mask_identical<1.0` | 有像素在 mask 外被改 | 看 `changed_pixels`；先确认没有缩放画布，再确认文字没有溢出 mask |
| `collisions` 非空 | 两个标签挨太近 | 缩小其中一个的 `size_ratio` 或调整框（不要挪动标签语义位置） |
| `status: partial` 但看不出问题 | `result.json.limitations` | 那里列了每一条触发降级的原因 |

## C. 结果看着还行，但可能被判错

| 风险 | 自查 |
|---|---|
| 语言版本给多了/给少了 | 案例要英文就只出英文；不要"顺手"加中文 |
| 删了限定语 | 看渲染记录的 `integrity_warning`；`approximately`、`in vitro`、`相对于` 不能丢 |
| 单位写法不统一 | 同一张图里 `mg/mL` 与 `mg/ml` 不能混用 |
| 字号忽大忽小 | 同类标签的 `size_ratio` 应一致 |
| 擦了别的东西 | `extra_cleared_ink` 会给出扩边区域里原有墨迹的比例；>4% 要回头看 |
| 目测框偏了 | 用 `crop_preview.py --box` 放大复核，框要完整包住旧文字 |

## D. 输出文件

必须存在：

```
/app/output/figure.png          （或契约指定的图片名）
/app/output/labels_check.json
/app/output/labels_check.md
/app/output/result.json
```

`result.json` 里的 `case_id` 来自案例，不许编；`status` 与 `verification.passed` 必须一致。
