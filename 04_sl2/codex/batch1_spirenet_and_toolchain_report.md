# Batch 1 · SpireNet 与算法工具链

- 新增 SILENT、DEFECT、REGENT、NECROBINDER、FOOL 的 SpireNet 注册与 v2.2 EMA 权重。六角色均通过严格权重加载和 checkpoint 角色元数据校验。v2.1 Ironclad 使用 `16775963` / 27 表，五个 v2.2 权重均使用 `134216475` / 32 表。两组模型的 `vocab.hash=-2099757099`、`catalog.hash=-1799481386` 均与本地合约一致。权重来源见 [SpireNet Releases](https://github.com/YuuLuo/spirenet/releases)。
- 宿主保留基础帧 profile，两套模型 profile 启用完整选牌映射，并强制校验 15 个 draw patches。Release 构建 0 警告、0 错误，分发目录中的 mod DLL 与构建产物逐字节一致。
- Python 推理缓存最多常驻两个引擎，缓存未命中时先淘汰再加载。checkpoint、开局、锦标赛排队和每次私有帧决策均校验角色，覆盖接管恢复后的首次决策。
- 生成工具按角色专门化 system prompt。新生成和修复既有文件共用暂存验收流程，合成、反循环、确定性及启用时的无头实机验收全部通过后原子发布。本批交付范围为 SpireNet 策略及工具链。

## 权重 SHA-256

| 角色 | 版本 | SHA-256 |
| --- | --- | --- |
| IRONCLAD | v2.1 | `7834cb9f99c75aaee9eb7b919f4fcf1b2ed443b529907e9d014df23ee33fc686` |
| SILENT | v2.2 | `a9637cc156e593df3516bb838cb0419f587d638efc31b201f68efeeb9175c96c` |
| DEFECT | v2.2 | `7ccd0b179b1835032d69410c169a5781e6501cc06481e1cb747172b28cf1225f` |
| REGENT | v2.2 | `d8a02d6ed8370731739ac248924414367459fa8af1c27417aafcd4839eafd2b7` |
| NECROBINDER | v2.2 | `db5b4ef330d0ef63f8ec53ec2eb7ad482ee8f5698b85a9b84c4bf5827fd02b6b` |
| FOOL | v2.2 | `579f2cad5bc2076ba39a35d7050fe924ad33d67e2e74370f56037322ac9d52c0` |

## 验收

- Ruff lint 与 format check 通过。
- [修改前](batch1_protected_before.sha256)与[修改后](batch1_protected_after.sha256)清单相同。覆盖 3,927 个现存文件，包含 10 个 Ironclad A0 bot 与原 Ironclad 权重。`ninefold/dist/ninefold/sts2.dll` 在两次清单中均为 `MISSING`。
- 定向回归分组通过 152 项。包括 `test_spirenet.py` 的 26 项，以及 `test_algorithms.py`、`test_sdk_and_verifier.py`、`test_tournament.py`、`test_unit.py` 的 126 项。覆盖 32 表重复牌、多选、确认与取消，原生 Survivor 弃牌，SILENT 中毒斩杀、角色错配及 LRU。无 torch 隔离单独复验通过。测试输出一条既有 Starlette 依赖弃用警告。
- 六角色在 `FLOWTEST`、A0 下均完成 25 步，逐角色均为 25 次模型决策、0 次回退。暂存目录中的示例策略也通过 SILENT A0 的 3 步实机门禁。Python 验证从项目根目录通过 `PYTHONPATH=backend` 使用本工作区源码。
- 所有模拟器、构建与测试以约定前缀无头运行。结束时 `ninefold`、`pytest` 和 verifier 残留进程均为 0。
