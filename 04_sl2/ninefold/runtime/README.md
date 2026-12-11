# 运行程序集

构建输入，随包分发在 `dist/ninefold/data_sts2_linuxbsd_x86_64/`。

| 文件 | 作用 |
| --- | --- |
| `sts2.dll` | 玩法核心层（早期代号命名） |
| `GodotSharp.dll` | 引擎绑定 |
| `0Harmony.dll` | 运行期补丁 |
| `sts2.xml` | 公共成员文档，宿主开发时查签名用 |
| `sts2.deps.json` `sts2.runtimeconfig.json` | 依赖与运行时清单 |

目录名与程序集名带 `sts2` 是早期代号遗留，装配链路依赖它，不要改。
