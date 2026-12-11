# 资源

`pck/` 是资源包展开树，装配时由引擎打包成 `dist/ninefold/ninefold.npk`。

- `pck/extracted/localization/` 17 种语言 JSON，中文在 `zhs/`
- `pck/extracted/` 场景 `.tscn`、材质 `.tres`、着色器

数值与文案都在这层，改内容不发版。用 `tools/pck/pcktool.py` 校验包结构。
