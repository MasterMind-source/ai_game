# Mod 加载机制

## 目录

`ModManager.LoadMods` 里写死（`ModManager.cs:496-509`）：

```csharp
string executablePath = OS.GetExecutablePath();
string path  = Path.Combine(Path.GetDirectoryName(executablePath), "mods");
string path2 = Path.Combine(Path.GetDirectoryName(executablePath), "mods_STEAMTEST");
```

即：

- 本地 mod：`<游戏根>/mods/**`（递归，允许任意子目录组织，`ReadModsInDirRecursive`）
- Steam 测试分支 mod：`<游戏根>/mods_STEAMTEST/**`
- Steam 创意工坊：`SteamInitializer.Initialized` 为真时 `ReadSteamMods()`

同 ID 同时存在时会按来源与版本仲裁，工坊版本更高时禁用本地版本（`ModManager.cs:1035-1089`）。

## 清单

`ModManifest` 是 JSON（文件名 `*.json`），字段：`id`、`name`、`author`、`version`（语义化版本）、`dependencies[]`、`minGameVersion`、`hasDll`，另有 steam 分支 min/max 限制（`ModManager.cs:194`）。清单读入后在递归扫描中被收集。

## 代码注入

- 每个 `Mod` 持有 `List<Assembly> assemblies`；有 `ModInitializerAttribute` 则调其初始化方法，否则 `Harmony.PatchAll(assembly)`（`ModManager.cs:1600-1601`，Harmony 实例名 `author + "." + modId`）。
- `0Harmony.dll` 2.3 MB 直接随包发布，`ModManager.cs:1761` 还把 Harmony 程序集加入解析回退。
- Mod 可注册子类型：`ReflectionHelper.GetSubtypesInMods<T>()` 被控制台（`AbstractConsoleCmd`）、模型表等复用，所以 mod 能加命令、加卡、加遗物。
- Mod 本地化走 `res://{mod.manifest.id}/localization/{language}/{file}`（`ModManager.cs:342`）。
- 装配失败会挂 `AppDomain.AssemblyResolve` 回退（`ModManager.cs:484-494`）。

## 连带效果

- `ModManager.IsRunningModded()` 为真即解锁控制台全部 39 条调试命令（见 `01_作弊控制台.md`）。
- 游戏已在本机出现过 mod 痕迹：`~/.var/app/com.valvesoftware.Steam/.cache/com.ritsukage.sts2-RitsuLib`，存档侧也有 `modded/` 与 `mod_data/` 目录。
- 开启 modding 后 `UserDataPathProvider.IsRunningModded` 改变存档目录归属，普通与 modded 存档互不覆盖。
