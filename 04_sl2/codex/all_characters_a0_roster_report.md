# 全 6 角色 A0 大模型算法满编阵容与全角色 SpireNet 终验报告

完成时间：2026-12-09T16:29+08:00。本次在完成 `SILENT` A0 10 席与全 6 角色 SpireNet RL 接入后，补齐全部剩余 4 角色（`DEFECT`、`REGENT`、`NECROBINDER`、`FOOL`），实现 **全 6 角色 60/60 满编**。

当前 `AlgorithmRegistry()` 共加载 **67 项全部可用策略**（66 个本地算法 + 1 实时 LLM，全部 66 个本地算法 `implementation_sha256` 唯一）：

- **Ironclad-A0**：10 席
- **Silent-A0**：10 席
- **Defect-A0**：10 席
- **Regent-A0**：10 席
- **Necrobinder-A0**：10 席
- **Fool-A0**：10 席
- **SpireNet-RL**：6 席
- **LLM**：1 席

## DEFECT A0（10/10 满编入库）

| Algorithm ID | Model | Env File | 文件大小 B | Live 25 步 | Live 平均耗时 ms | implementation_sha256 |
| --- | --- | --- | ---: | --- | ---: | --- |
| `defect_a0_gpt62sol` | `gpt-6.2-sol` | `ww.env` | 35772 | 通过（25/25） | 0.543 | `dc129cb4f26a22b1f782cedf0d7125970125b7e16169d43c69218770781ac55d` |
| `defect_a0_gpt61sol` | `gpt-6.1-sol` | `ww.env` | 31244 | 通过（25/25） | — | `8817e849e2e07ab13544f9d9bd5aecde7dbc0db1dcaad36eba81be7e5f345fb9` |
| `defect_a0_gpt6sol` | `gpt-6-sol` | `ww.env` | 30221 | 通过（25/25） | — | `1513155c913876e8f422541d3aaf2e0b8f0d75a70fd645fa6cf6a43b83124fd8` |
| `defect_a0_claude_opus_5_5` | `claude-opus-5-5` | `zc_cc.env` | 40167 | 通过（25/25） | — | `187948d1576b8c76638cfe777abcc150767ba66ffbf5f6c46222a0210d4b72a4` |
| `defect_a0_claude_sonnet_5_5` | `claude-sonnet-5-5` | `zc_cc.env` | 46775 | 通过（25/25） | — | `0a5e34b7088693a1aa97d09ae3e9aec24a08152da1c33b50043638d804076908` |
| `defect_a0_claude_fable_5_2` | `claude-fable-5-2` | `zc_cc.env` | 35910 | 通过（25/25） | — | `650b06aa0acd1447b96ad97eda7280f53487f57a1e624552db67ad54e784d2fa` |
| `defect_a0_gemini_4_neon` | `gemini-4-neon` | `seven_gemini.env` | 91825 | 通过（25/25） | — | `43c2ce17530d68c2c03143186e01f8f30b1a093110a0cac498e4e9f13897014a` |
| `defect_a0_deepseek_flash` | `deepseek-flash` | `ds.env` | 43578 | 通过（25/25） | — | `6237535c3ff6d98cfa48c5d29207c89bc1be44e97b60160d2ee4f51aaebfb3b8` |
| `defect_a0_glm_5_3` | `glm-5.3` | `zc_china.env` | 45006 | 通过（25/25） | — | `f7c497765bf52bd21dd41839406e4620064d06a6bc6929c4496143c790749348` |
| `defect_a0_kimi_k3` | `kimi-k3` | `zc_china.env` | 28455 | 通过（25/25） | — | `e91191f7623f8db807e3cac1ea529fa9dd47534319b6937997a5249a8ecd8548` |

## REGENT A0（10/10 满编入库）

| Algorithm ID | Model | Env File | 文件大小 B | Live 25 步 | Live 平均耗时 ms | implementation_sha256 |
| --- | --- | --- | ---: | --- | ---: | --- |
| `regent_a0_gpt62sol` | `gpt-6.2-sol` | `ww.env` | 25487 | 通过（25/25） | 0.501 | `f4855468a45924eb6cacc48242ecb20e1ebd7469295f7609b8e8b9c8e1880c7f` |
| `regent_a0_gpt61sol` | `gpt-6.1-sol` | `ww.env` | 22669 | 通过（25/25） | 0.422 | `b3a88e7adc3ad4c1f0305fae25a601a2e94ee0d0c321218d42a583cd7a80c3d1` |
| `regent_a0_gpt6sol` | `gpt-6-sol` | `ww.env` | 18879 | 通过（25/25） | 0.604 | `79d4d6677a9a5e7fcfe3f0f6c8a05d26a421a290180181ba9e5cad305729b864` |
| `regent_a0_claude_opus_5_5` | `claude-opus-5-5` | `zc_cc.env` | 35409 | 通过（25/25） | 0.817 | `deffc818acaef68913c9912b7b16baa834305397510ef4107a133490d26ea100` |
| `regent_a0_claude_sonnet_5_5` | `claude-sonnet-5-5` | `zc_cc.env` | 45651 | 通过（25/25） | 0.564 | `e6d1d8cda794a6eae87f73f656e94bd1648762c9a633a4e0bd0ae425253f2880` |
| `regent_a0_claude_fable_5_2` | `claude-fable-5-2` | `zc_cc.env` | 47536 | 通过（25/25） | 0.672 | `4fd436e295a6e69bcc8b218911ed5aa2f779ed732ee7b4a36785f10e656a250d` |
| `regent_a0_gemini_4_neon` | `gemini-4-neon` | `seven_gemini.env` | 106895 | 通过（25/25） | 1.52 | `a970b38068325671d5487cc8a81f39374c538c8f5884c296e979f8cf0624b5f9` |
| `regent_a0_deepseek_flash` | `deepseek-flash` | `ds.env` | 32048 | 通过（25/25） | 0.627 | `b2fb7306ba870b0b95a16913343be16e6356b9729a6a44730e24f4639137b3d2` |
| `regent_a0_glm_5_3` | `glm-5.3` | `zc_china.env` | 36238 | 通过（25/25） | 0.435 | `986bfd96e6d14230ffcaa63f88944af0ce081c2922a18f06d1ed6cf07a6dbe6a` |
| `regent_a0_kimi_k3` | `kimi-k3` | `zc_china.env` | 35728 | 通过（25/25） | 0.444 | `6021b0e005c6dc99d98a0ce5c2bb32e238ac2879103fe52b75024377bcbecb94` |

## NECROBINDER A0（10/10 满编入库）

| Algorithm ID | Model | Env File | 文件大小 B | Live 25 步 | Live 平均耗时 ms | implementation_sha256 |
| --- | --- | --- | ---: | --- | ---: | --- |
| `necrobinder_a0_gpt62sol` | `gpt-6.2-sol` | `ww.env` | 20744 | 通过（25/25） | — | `c4b5a0994c3385b9356db5ce8b4432d532ab3411edf03530120e6391e6c4849d` |
| `necrobinder_a0_gpt61sol` | `gpt-6.1-sol` | `ww.env` | 24773 | 通过（25/25） | — | `b441edec0d0a69bad42d1967598b9be13dfa6b76ec25633a1906e0ac5fdb85bc` |
| `necrobinder_a0_gpt6sol` | `gpt-6-sol` | `ww.env` | 20281 | 通过（25/25） | 0.589 | `5863cbcd6382c26291a4a14ea3a60aff0bec254f6825c44cc9eb9a617c22fc83` |
| `necrobinder_a0_claude_opus_5_5` | `claude-opus-5-5` | `zc_cc.env` | 47808 | 通过（25/25） | — | `32e8581cf37542c7fc3669f0d1584650fa98149a225b5d70660e10912332028f` |
| `necrobinder_a0_claude_sonnet_5_5` | `claude-sonnet-5-5` | `zc_cc.env` | 35102 | 通过（25/25） | — | `7331d2e973995db694be5fd2a82bde27926049bab1b99915b9e1732b83794037` |
| `necrobinder_a0_claude_fable_5_2` | `claude-fable-5-2` | `zc_cc.env` | 45098 | 通过（25/25） | — | `c7c6a2a67520738f617db08f978e5a12cf5135a6d77fe8d2134c755921baaadb` |
| `necrobinder_a0_gemini_4_neon` | `gemini-4-neon` | `seven_gemini.env` | 110582 | 通过（25/25） | — | `6e98ac39bbb1665c69996b1b6e946ced70a06bffded3710d2ae27a4dbc50e90f` |
| `necrobinder_a0_deepseek_flash` | `deepseek-flash` | `ds.env` | 39577 | 通过（25/25） | — | `d310e1efe06ed303cd9464e2be96658d72b5527cda2cca4a2b251c3ce41d41d0` |
| `necrobinder_a0_glm_5_3` | `glm-5.3` | `zc_china.env` | 40432 | 通过（25/25） | — | `6f47dcbda4d8f927f67d887a0db23af9139d9a6df0f80747693e6339d5741e57` |
| `necrobinder_a0_kimi_k3` | `kimi-k3` | `zc_china.env` | 63481 | 通过（25/25） | 1.086 | `35c4900a4ef1dd53aa59dbd2a7944b3846714bdd65403b2bb2b4546064c70436` |

## FOOL A0（10/10 满编入库）

| Algorithm ID | Model | Env File | 文件大小 B | Live 25 步 | Live 平均耗时 ms | implementation_sha256 |
| --- | --- | --- | ---: | --- | ---: | --- |
| `fool_a0_gpt62sol` | `gpt-6.2-sol` | `ww.env` | 38332 | 通过（25/25） | — | `be8eb3465d3571edf02845deece81185ccc8770a2bff43130adda412e901cd28` |
| `fool_a0_gpt61sol` | `gpt-6.1-sol` | `ww.env` | 20340 | 通过（25/25） | — | `8318df5fff9f68632aae0aa57d8da33d67091bcc796e5133523f8340817f64ad` |
| `fool_a0_gpt6sol` | `gpt-6-sol` | `ww.env` | 20128 | 通过（25/25） | — | `0aef91d59dffa4fc8a61c69bc79e04f99c3bb4e00d73c5f1a263701710c01beb` |
| `fool_a0_claude_opus_5_5` | `claude-opus-5-5` | `zc_cc.env` | 41128 | 通过（25/25） | 0.558 | `678c10f0d2901bce0cda501517fda94d2d30cc290931a62174530059b8b98907` |
| `fool_a0_claude_sonnet_5_5` | `claude-sonnet-5-5` | `zc_cc.env` | 42767 | 通过（25/25） | 0.63 | `074b074f06ce355c5da4cfe0dbbb3753dce2cc66a0a0af74048137dbf3cb74ef` |
| `fool_a0_claude_fable_5_2` | `claude-fable-5-2` | `zc_cc.env` | 30339 | 通过（25/25） | 1.093 | `475d2e1a54ddce69d0677f56875169edd9fcfc53088f0b7d7988488f4a2c886e` |
| `fool_a0_gemini_4_neon` | `gemini-4-neon` | `seven_gemini.env` | 107664 | 通过（25/25） | — | `73658761daafab1114d4482def00d7c4a7fcea9ec78196bb45952638a85492cb` |
| `fool_a0_deepseek_flash` | `deepseek-flash` | `ds.env` | 41501 | 通过（25/25） | — | `f4288c9017a25f9f306c40a9abe8e17c76a141ed332f54f96a8c92c564ebc8bc` |
| `fool_a0_glm_5_3` | `glm-5.3` | `zc_china.env` | 37566 | 通过（25/25） | 0.506 | `f195d61e0db110e35ea3a0f8f08fe1634236be15d0e14a103ec89cdca9d1d871` |
| `fool_a0_kimi_k3` | `kimi-k3` | `zc_china.env` | 52241 | 通过（25/25） | 0.795 | `351a9a484d74399f3ad4c3f5ee410d2af2ce75ffe4b3c5a1d912460818306e19` |

## 最终回归与红线审计

- **Ruff**：`ruff check backend` & `ruff format --check backend` 全通过（174 文件已格式化）。
- **无头 pytest**：`test_algorithms.py`、`test_sdk_and_verifier.py`、`test_phase_b.py` 全量 **181 passed, 0 failed**（覆盖全部 66 个本地算法的合成合法性、按角色匹配、确定性、反循环与注册表集成）。
- **保护区 SHA-256**：对照 `codex/batch1_protected_before.sha256` 逐文件核验 **3,928 项**（含 `ninefold/src/Core/`、`data/userdata.template/`、`agents/base.py`、`agents/sdk.py`、`runtime/sts2.dll`、原 10 个 Ironclad A0 bot 与原 Ironclad 权重），**0 变动**。
- **合规与残留**：全部 50 个新增大模型算法均由 `generate_bot.py --live-steps 25` 调用指定模型 API 真实生成与自动修复（零手写/零手改）；API Key 扫描 **0 泄露**；`.sl2-bot-*` 残留为 **0**；残留 `ninefold`/`pytest` 进程为 **0**。
