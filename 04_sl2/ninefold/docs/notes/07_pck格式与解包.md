# 资源包格式与解包

## 头部（实测，`od` 取证）

```
0x00 "GDPC"            0x04 pack_version=3     0x08 4.5.1 版本三元组
0x14 pack_flags=2      0x18 file_base(u64)=0x70
0x20 目录 MD5(16)      0x30 目录 IV(32，全零 → 目录未加密)
```

- `pack_flags = 2` 只有 `PACK_REL_FILEBASE`：条目 offset **相对于 file_base**，绝对偏移 = `file_base + offset`。这是第一版解包器踩到的坑（直接按绝对偏移读会全部 md5 不匹配）。
- 全部 13 600 条目 `flags = 0`，无一条 `PACK_FILE_ENCRYPTED`，也没有 `PACK_DIR_ENCRYPTED` → 不需要 `script_encryption_key`。
- 目录在**文件末尾**：`count(u32)` + 条目序列 `path_len(u32) / path / offset(u64) / size(u64) / md5(16) / flags(u32)`（每条 36 字节定长附加数据）。

## 工具

`tools/pck/pcktool.py`（本目录，只读）：

```bash
python3 pcktool.py list    <pck> <out.tsv>
python3 pcktool.py cat     <pck> <res-path>
python3 pcktool.py extract <pck> <outdir> [ext ...]
```

定位目录的方式是向后扫描并校验条目链恰好收在 EOF；读取时按 `REL_FILEBASE` 加基准并逐条校验 MD5，命中即还原原始字节。

## 内容画像（`evidence/pck_inventory.tsv`，13 600 条）

| 类型 | 数量 | 类型 | 数量 |
|---|---|---|---|
| `.import` | 4 470 | `.tscn` | 1 060 |
| `.ctex` | 4 028 | `.json` | 787 |
| `.tres` | 2 361 | `.spatlas` | 178 |
| `.md` | 131 | `.gdshader` | 102 |
| `.remap` | 56 | `.gdc` | 56 |
| `.mp3` | 50 | `.fontdata` | 22 |

顶级目录：`images` 5 777、`.godot` 4 473、`scenes` 1 071、`localization` 914、`animations` 733、`materials` 164、`debug_audio` 127、`shaders` 122、`addons` 72、`src` 65。

## 已提取产物

- `assets/pck/extracted/localization/`：17 种语言的 JSON，中文 `zhs/cards.json` 1 501 条 key（`X.title` / `X.description`，描述是 `{Damage:diff()}` 模板）
- `assets/pck/extracted/` 下 `.tres` 2 361 个（图集、骨骼、材质、总线布局）

## 要点

- `.cs` 源码**不在**包里（早期用 `strings` 数到 4 157 个 `.cs` 命中的是 `.import` 配置里的源路径），逻辑只在 `sts2.dll`；`.gdc` 仅 56 个 GDScript 残留。
- `.md` 131 个是补丁说明，`.json` 里除本地化还有 `fonts/preload_manifest.json` 等清单。
- 卡牌数值不在 `.tres` 里（`.tres` 是 `AtlasTexture` 之类视图资源），改数值改 DLL。
- 包目录在 EOF，追加/替换条目需要重写整包；只读取不影响安装目录。
