# 杀戮尖塔2模拟 · DeepSeek 鲸鱼娘人设、可拖拽局内立绘与吐槽语音实施方案（v2.0 · 执行定稿）

> **本版调整（v1.0 → v2.0）**：按用户最新确认直接进入全链路实施：
> 1. **资产直接复用参考项目（MIT 归属保留）**：
>    - 人设直接复用并微调自 [Kaalia0912/dsh-whale-musume-persona](https://github.com/Kaalia0912/dsh-whale-musume-persona)（`PERSONA.md`）；
>    - 立绘与精选动画直接复用自 [PC2005-cloud/dsh-pet](https://github.com/PC2005-cloud/dsh-pet)（`dsh-pet/assets/main-character.png`、精选表情图及精选透明动画，如待机呼吸/被鼠标拖拽悬空/开心跃动/傲娇生气/害羞惊讶/玩游戏气急败坏等，借助本机 `ffmpeg` 转换为 Godot 原生轻量 PNG/WebP 立绘或控制帧数的序列帧，落地至 `data/companions/whale_musume/`）；
>    - 语音直接对接 [2177302423qqcom-byte/whale-voice](https://github.com/2177302423qqcom-byte/whale-voice) 的 10 情感 HTTP Daemon 协议（`http://127.0.0.1:7864` `/health` `/tts` `/warm`），并同步打通本机已配好的 `/home/master/data/api/doubao_tts.env`（火山引擎 `seed-tts-2.0` / `volcengine-tts-v3`，选用契合鲸鱼娘的软糯少女音色）实现零显存开箱即用发声；如本地未起 `whale-voice` 或无参考音色时清晰提示并支持切换。
> 2. **局内可拖拽悬浮立绘提前至主干交付**：对战局内直接可见鲸鱼娘立绘 + 吐槽气泡，支持鼠标按住拖动调整位置、滚轮缩放、位置记忆与复位；严格按 Codex P2-7 评审纳入 `SimArenaLayout._Input()` 统一命中与捕获记账，不干扰游戏卡牌拖拽与点击。
> 3. **语音内容聚焦「鲸鱼娘发言吐槽」**：在鲸鱼娘人设下专门引导模型输出 `speech`（一句 10–35 字、带鲸鱼娘傲娇/数据海/白米饭风格的局势吐槽或解说）与 `emotion`（10 种情感枚举），同时驱动立绘表情/气泡与 TTS 语音朗读。
> 4. **完整保留 Codex 全部 P0/P1/P2 安全与生命周期防线**。

---

## 1. 红线与不变约束

1. **只读保护区零修改**：
   - `ninefold/src/Core/`、`data/userdata.template/`、`ninefold/runtime/sts2.dll`、`ninefold/dist/ninefold/sts2.dll`；
   - `backend/sl2_arena/agents/base.py`、`sdk.py`、`heuristic.py` 及既有 60 个 `*_a0_*.py` bot（修改前后逐一比对 60 个规则 Bot 的注册 `implementation_sha256` 必须 100% 一致；仅 `llm` 条目因改动 `llm.py` 预期更新）。
2. **宿主纯托管规范**：
   - `ninefold.sim` 维持 .NET 9 纯托管 C#（GodotSharp 4.5.1.0），禁止 P/Invoke，使用游戏内置中文字体；
   - `NuGetAudit=false make -C ninefold sim` Release 0 警告 0 错误，且源码与 `ninefold/dist/ninefold/mods/ninefold.sim/` 逐字节同步。
3. **Headless / 系列模拟 / 可见回放零副作用**：
   - 伴玩舞台与语音仅在**前台实时观战**（`not headless` 且 `not isinstance(agent, ReplayAgent)`）启用；
   - Headless、系列模拟与可见 GUI 回放零语音调用、不改变 `canonicalDigest` 与确定性重放。
4. **安全与隐私边界**：
   - 严禁在任何代码、日志、异常或载荷中泄露任何 API Key 明文；
   - `hud.push` 仅传受限 `packId`、64 位 hex `cacheId` 与 `wav` 枚举，绝不传任意绝对路径；两端拒绝越界、符号链接与重解析点。

---

## 2. 四大核心交付模块

### 模块 A：鲸鱼娘人设与「发言吐槽」契约（`personas.py` + `llm.py` + `config.py` + `registry.py`）
- 在 `backend/sl2_arena/agents/personas.py` 新增内置人设 **`whale_musume`（鲸鱼娘 · 发言吐槽）**，保留 MIT 来源说明（`Kaalia0912/dsh-whale-musume-persona`，注明社区二创）：
  - 复用深海蓝白鲸鱼少女核心设定（鳍耳、鲸尾、数据海、爱白米饭、介意被叫大肥鱼、傲娇嘴硬心软、不用“喵”）；
  - 融合《杀戮尖塔 2》战局吐槽指令：在保证出牌/选牌决策绝对客观、算准伤害与 Buff 的前提下，额外输出一句生动自然的**局势发言吐槽**（`speech`，10–35 字，不含 `action_id`/JSON/括号动作戏）和对应情绪 `emotion`（`tender / happy / excited / proud / curious / shy / wronged / sad / sleepy / neutral`）。
- 在 `backend/sl2_arena/agents/llm.py` 定义 frozen 子类 `LLMDecision(AgentDecision)`（不改 `base.py`），携带可选 `emotion: str | None = None`、`speech: str | None = None`：
  - 仅在伴玩启用或选用 `whale_musume` 等带伴玩配置时引导模型输出 `emotion` 与 `speech`；
  - `_parse()` 对可选字段宽容：非法/缺失时静默归一或回退到清洗后的 `summary`，**绝不让合法动作触发重试**；确保 `replace()` 保留扩展字段且兼容旧 JSON 与 `fallback`。

### 模块 B：复用 `dsh-pet` 鲸鱼娘立绘资产包（`data/companions/whale_musume/`）
- 从 `PC2005-cloud/dsh-pet`（MIT，保留 `THIRD_PARTY_NOTICES.md`）拉取核心立绘与精选表情/状态素材（`main-character.png` 及对应情绪/状态图；若可获取轻量化透明动图/视频则用本机 `ffmpeg` 转成有解码体积上限的 PNG/WebP 帧序列，单状态控制在 ≤ 24 MiB 内；否则以清晰透明 PNG 多表情差分 + Godot `Tween` 呼吸/说话微弹/拖拽摇晃/危血抖动呈现）：
  - `manifest.json` 映射标准状态：`idle`、`thinking`、`talking`、`drag`、`happy`、`excited`、`proud`、`curious`、`shy`、`wronged`、`sad`、`sleepy`、`victory`、`defeat`；
  - 缺图逐级回退至 `idle.png`；同时提供 `backend/sl2_arena/companion/pack_builder.py`（`ffmpeg` DIY 素材导入工具，方便用户后续自由替换或导入 `dsh-pet` 的 WebM 动画）。

### 模块 C：局内可拖拽鲸鱼娘立绘舞台 + 原生 WAV 播放（`SimCompanionStage.cs` + `SimArenaLayout.cs` + `SimHudOverlay.cs`）
- **对战局内直接可见，可自由拖动调整位置**：
  - 构建 `SimCompanionStage.cs`（挂在 `SimHudOverlay` 独立悬浮层，默认停靠在分屏右下角/侧栏边缘，不遮挡核心出牌区）；
  - **可拖动 + 可调大小**：
    - 纳入 `SimArenaLayout._Input()` 统一命中与捕获记账（严格按 Codex P2-7）：按住立绘命中区时归入面板/舞台捕获而非 `_gameButtons`，支持跨游戏区与侧栏自由拖动，处理跨界释放、滚轮缩放（如 `0.6×–1.5×`）、双击复位，以及在 `F8`、失焦、模态窗、切回大厅时安全清理拖拽捕获；
    - 拖拽状态实时切到 `drag` 表情/姿态；位置与缩放保存到本地用户配置（或内存会话持久化）便于复用；
    - 伴玩立绘上方附带精致圆角深海蓝**发言吐槽气泡**（展示 `speech`）与紧凑工具条（静音 / 隐藏 / 复位）；随 `F8` 纯净全屏自动隐藏。
- **原生 PCM WAV 播放 + `hud.push` 快照去重**：
  - `NativeHud`（`native_hud.py`）作为单一发布者，在 `hud.push` 载荷中纳入 `companion` 字段并严格计入 63 KiB / 64 KiB 裁剪预算（超限时优先去音频引用、再缩台词）；
  - 语音仅在动作/父动作确认结算（`committed`）后入队，通过 `{ generation, seq, cacheId, format: "wav" }` 随快照重复携带，宿主按 `(session, generation, seq)` 去重，杜绝 12 Hz 覆盖漏播；
  - 宿主用 `AudioStreamPlayer` 加载受限缓存目录下的 WAV（校验字节/时长上限、拒绝越界与符号链接），播报时立绘切入 `talking` + 对应情绪表情，`Finished` 后切回 `idle`；暂停、接管、静音、切局、宿主 `reset` 时立刻递增 `generation` 并 `Stop()` 清空 `Stream`、显式释放纹理/音轨/Tween。

### 模块 D：情感语音服务（`backend/sl2_arena/voice/`）+ 大厅配置与试听（`arena_lobby.gd` + `RunRequest`）
- **统一 `VoiceService`**：
  - 全局单在途合成 + 仅保留最新 1 条待播（丢弃过期旧句），连接/首包/总时限与响应体上限保护；
  - 原子 WAV 磁盘缓存（同目录临时文件校验后原子重命名，缓存键含 `provider/model/voice/emotion/encoding/text` SHA-256）；
  - 播报频率支持 `每步吐槽` / `关键节点吐槽（默认）`（开战、危血、斩杀、Boss/精英、事件/奖励、胜负，或间隔超过阈值）；
- **双语音后端（均可在大厅显式切换，默认开关可控）**：
  1. **`doubao_tts`（火山引擎 `seed-tts-2.0` / `volcengine-tts-v3`）**：先通过只读/小样本探针实测验证 `/home/master/data/api/doubao_tts.env` 的鉴权头、资源 ID、可用软糯少女音色与 PCM WAV 返回帧格式（绝不打印 Key），实现 0 本地显存、秒级出声；
  2. **`whale_voice`（本地 `IndexTTS2` R6 HTTP Daemon，默认 `http://127.0.0.1:7864`）**：完整实现 `/health`、`/tts`（10 种情感预设）、`/warm`（预热常用爬塔吐槽句）客户端，并建立与 `SpireInferencePool` 共享的 **RTX 4060 8GB GPU 互斥协调器**（本地 `whale_voice` 与 SpireNet CUDA 缓存严格互斥，避免 8 GB 显存 OOM；离线/不可用时明确提示或按授权降级）；
  3. **`off`（静音仅气泡）**。
- **大厅与 API 贯通（`arena_lobby.gd` + `manager.py` + `app.py`）**：
  - 保持 `RunRequest` `extra="forbid"`，新增显式 `companion_config` 字段（`enabled`、`pack_id`、`voice_provider`、`voice_mode`、`muted`、`allow_fallback`）；
  - 大厅单局选择 `语言模型`（尤其是选用 `鲸鱼娘` 人设时）直接展示伴玩形象预览、语音后端选择、播报频率、以及独立可取消的「试听吐槽」按钮；支持环境变量快捷预填。

---

## 3. 全程 Headless 验收门禁

1. **构建与同步**：`NuGetAudit=false make -C ninefold sim` 0 警告 0 错误，`ninefold/src/mods/ninefold.sim/` 与 `ninefold/dist/ninefold/mods/ninefold.sim/` 逐字节一致。
2. **静态检查与全量回归**：`ruff check backend` & `ruff format --check backend` 通过；无头全量 `pytest -q backend/tests -k 'not (test_strict_replay and wayland)'` 100% 通过。
3. **专项测试**：
   - 60 个既有规则 Bot 注册 `implementation_sha256` 前后逐一核对 100% 不变；
   - `LLMDecision`（`replace()`、旧 JSON、畸形可选字段不重试、fallback）、63/64 KiB 真实 RPC 序列化边界、受限 `packId`/`cacheId` 防越界与符号链接拒绝、音频去重/停播/资源释放、拖拽输入捕获不误触游戏手势、Headless/系列模拟/`ReplayAgent` 零语音调用、API Key 零泄露；
   - 真机短实测：① 用 `/home/master/data/api/ds.env`（`deepseek-flash` + `whale_musume` 人设）跑 6~8 步 Headless 实测，核验鲸鱼娘人设与发言吐槽质量；② 实测 `/home/master/data/api/doubao_tts.env` 合成一条真实鲸鱼娘吐槽 WAV 并验证 Godot Headless 成功加载解码（如本地未部署 `whale-voice` daemon，则用本地 mock HTTP server 完整验证 `/health` `/tts` `/warm` 与 GPU 互斥逻辑）。
4. **收尾清理**：临时目录清理干净，残留 `ninefold` / `pytest` 进程数为 0。
