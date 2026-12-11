# 四川血战到底规则原子化装配 + AI 去预设热替换配置方案

本文档对应两项核心升级目标：
1. **四川血战到底细化**：将每一项地方细分规则拆分为独立开关与参数，全部支持声明式装配、冲突校验与前后端实时热组合。
2. **AI 设置中性默认化与热插槽化**：移除所有写死在代码/前端里的硬编码人设和台词，全部归零为干净的默认设置，同时为每个席位预留标准化的独立覆写槽位，后期无需改代码即可随时替换任意席位的预设、提示词与发言内容。

---

## 一、四川血战到底细化：全规则可装配架构

### 1.1 规则拆解清单（五大维度，26+ 原子可装配项）

所有细分规则统一收口为强类型配置 Schema `SichuanRuleOptions`，既可写在 `configs/rules/sichuan_blood.yaml` 中作为基准配方，也可在开局/API/前端中通过 `rule_overrides` 任意覆写单项：

| 分组 | 可装配规则键 | 可选值 / 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| **一、开局装配** | `enable_swap_three` | `bool` | `true` | 是否开启「换三张」 |
| | `swap_three_mode` | `same_suit` / `any_suit` | `same_suit` | 同色换三张 vs 任意花色换三张 |
| | `swap_three_direction` | `random` / `clockwise` / `counterclockwise` / `opposite` | `random` | 换牌方向（随机/顺/逆/对家） |
| | `enable_ding_que` | `bool` | `true` | 是否开启「定缺」 |
| | `must_discard_missing_first` | `bool` | `true` | 手里有缺门牌时是否强制先打缺门 |
| **二、行牌响应** | `allow_multi_hu` | `bool` | `true` | 一炮多响（开） vs 截胡（关） |
| | `enable_pass_hu_lock` | `bool` | `true` | 过胡锁（过水不胡）开关 |
| | `pass_hu_lock_scope` | `same_turn` / `same_tile` | `same_turn` | 过胡后锁同巡所有胡牌 vs 仅锁同张 |
| | `allow_rob_gang` | `bool` | `true` | 是否允许「抢杠胡」（补杠触发） |
| | `gang_requires_non_missing` | `bool` | `true` | 是否禁止对缺门花色开杠 |
| **三、胡牌与番型** | `base_score` | `int` (`1..100`) | `1` | 底分 |
| | `max_fan` | `int` (`0`=不封顶 / `8` / `16` / `32` / `64`) | `16` | 倍数封顶上限 |
| | `zimo_rule` | `add_fan` / `add_base` / `none` | `add_fan` | 自摸加番（×2）/ 自摸加底（+1底）/ 不加 |
| | `gang_shang_hua_rule` | `as_zimo` / `as_dianpao` | `as_zimo` | 杠上开花算自摸（三家赔）vs 算点炮（点杠包赔） |
| | `call_transfer` | `bool` | `true` | **呼叫转移**：杠上炮时将刚收的杠钱转给胡牌者 |
| | `fan_rules.seven_pairs` | `{enabled: bool, fan: int}` | `true / 2` | 暗七对（含龙七对自动叠加根番） |
| | `fan_rules.qing_yi_se` | `{enabled: bool, fan: int}` | `true / 2` | 清一色 |
| | `fan_rules.dui_dui_hu` | `{enabled: bool, fan: int}` | `true / 1` | 对对胡（碰碰胡） |
| | `fan_rules.dai_yao_jiu` | `{enabled: bool, fan: int}` | `true / 2` | 全带幺九 |
| | `fan_rules.jiang_dui` | `{enabled: bool, fan: int}` | `true / 3` | 将对（2/5/8 对对胡） |
| | `fan_rules.jin_gou_diao` | `{enabled: bool, fan: int}` | `true / 1` | 金钩钓（单吊全副露） |
| | `fan_rules.men_qing` | `{enabled: bool, fan: int}` | `false / 1` | 门前清（可选地方变体，默认关） |
| | `fan_rules.zhong_zhang` | `{enabled: bool, fan: int}` | `false / 1` | 断幺九/中张 2~8（可选地方变体，默认关） |
| | `fan_rules.gen` | `{enabled: bool, fan_per_gen: int}` | `true / 1` | 根/带杠加番 |
| | `fan_rules.tian_di_hu` | `{enabled: bool, fan: int}` | `true / 3` | 天胡 / 地胡 |
| | `fan_rules.haidi` | `{enabled: bool, fan: int}` | `true / 1` | 海底捞月 / 海底炮 |
| **四、刮风下雨** | `enable_gang_scoring` | `bool` | `true` | 是否开启即时刮风下雨杠钱 |
| | `dian_gang_points` | `int` | `2` | 点杠/直杠赔付倍数（乘底分） |
| | `gua_feng_points` | `int` | `1` | 补杠（刮风）每活跃家赔付倍数 |
| | `xia_yu_points` | `int` | `2` | 暗杠（下雨）每活跃家赔付倍数 |
| | `gua_feng_immediate_only` | `bool` | `false` | 仅摸到立刻补杠算刮风，回头补杠不算钱 |
| **五、血战与流局** | `blood_battle_mode` | `until_one_left` / `single_win` | `until_one_left` | 血战到底（打至剩 1 家）vs 一胡即止 |
| | `check_flower_pig` | `bool` | `true` | 流局查花猪（手含缺门赔封顶） |
| | `check_ting` | `bool` | `true` | 流局查大叫（未听赔已听最大番） |
| | `enable_tui_shui` | `bool` | `true` | 流局未听牌退税（退还本局杠钱） |

### 1.2 自动装配与联动校验机制
1. **动态装配管线 (`RuleAssembler.assemble_with_overrides(rule_id, overrides)`)**：
   - `enable_swap_three=false` -> 自动从 `setup_phases` 移除 `swap_three`。
   - `enable_ding_que=false` -> 自动从 `setup_phases` 移除 `ding_que`，并自动联动校验：`check_flower_pig`、`must_discard_missing_first`、`gang_requires_non_missing` 必须关闭或自动降级为 `false`（并在接口返回提示）。
   - `blood_battle_mode="single_win"` -> 自动将 `round_flow` 装配为 `single_win_ends_round`，无需另写一套代码。
   - **配置快照留档**：每一次对局的完整生效 `resolved_options` 自动写入 JSONL 回放头部，确保哪怕改了任意单项规则，历史回放也能 100% 精准还原当时的规则配置。
2. **元数据自描述接口 (`/api/meta`)**：
   - 后端直接吐出每个规则项的 Schema（分组、中文名、控件类型 `toggle / select / number`、默认值、联动依赖），前端「规则装配」抽屉**按元数据自动渲染开关表单**，后期新增任何规则项都不需要重复手写前端表单代码！

---

## 二、AI 设置去预设默认化 + 席位热替换插槽架构

### 2.1 设计原则：全部默认归零，一切皆可按席位热替换

当前代码中存在的硬编码问题（将被彻底清理）：
- `LobbyPage.tsx` 硬编码了 `茶馆老友 / 牌桌心理战 / 算牌机器 / 稳健防守`。
- `session.py` 的 `_build_demo_mock_client` 把 3 套演示台词硬编码在了 Python 字典里。
- `prompt/chat_personas.yaml` 默认强制绑定了 3 个特定风格。

改造后的干净架构：

#### 1. 干净的中性默认值（不绑任何具体人设）
- **单人 + 3 AI 默认席位**：
  - `Seat 0`：`master`（本地人工玩家）
  - `Seat 1`：`AI-1`（默认配置）
  - `Seat 2`：`AI-2`（默认配置）
  - `Seat 3`：`AI-3`（默认配置）
- **4 AI 模拟默认席位**：
  - `Seat 0 ~ 3`：`AI-1`、`AI-2`、`AI-3`、`AI-4`（全部使用全局默认配置）
- **全局默认配置（`configs/ai_defaults.yaml`）**：
  - 默认决策模式：`scripted_ai`（默认策略 `default`，内部映射到标准牌效策略，且后期只需改这一行即可全局换默认策略）。
  - 切到 `realtime_llm` 时：默认 `llm_profile: "default"`、默认 `persona_id: null`（无特定人设，中性简洁风格）、默认 `chat_enabled: false`（按需逐席开启）。

#### 2. 每席独立的「可热替换插槽」（Seat Override Slot）
每个席位 `SeatSpec` 统一拥有以下可独立替换的扩展字段（均为可选，不填则自动继承全局默认）：

```yaml
seat: 1
name: "AI-1"
kind: "realtime_llm"                 # human | scripted_ai | realtime_llm
preset_id: null                      # 可选：指向 configs/ai_presets/*.yaml 中任意命名预设（默认 null）

# --- 决策插槽 ---
strategy_id: null                    # scripted_ai 时可指定策略名或外部 .py 策略路径
llm_profile: null                    # realtime_llm 时可指定模型 profile（如 default / deepseek / ollama）
decision_prompt_override: null       # 可选：覆盖本席位决策提示词（支持文件路径或直接文本）

# --- 发言插槽（仅 realtime_llm 且 chat_enabled=true 时生效） ---
chat_enabled: false                  # 默认关闭，按需开启
persona_id: null                     # 可选：指向 prompt/personas/*.yaml 人设文件（默认 null 中性）
chat_style_override: null            # 可选：直接输入本席位的自定义发言风格/指令
speech_bank_id: null                 # 可选：指向 prompt/speech_banks/*.yaml 发言内容库
custom_utterances: []                # 可选：直接传入/编辑本席位专属发言内容列表（最高优先级）
chat_cooldown_turns: null            # 可选：按席位覆写发言频率冷却回合
```

#### 3. 发言内容与预设资产的外部化（零改代码热替换）
建立干净的声明式资产目录，后端每次请求动态扫描加载（无需重启即可生效）：

```text
configs/
├── ai_defaults.yaml                 # 全局中性默认 AI 参数（无特定人设）
├── ai_presets/                      # 【后期扩展槽】按需放任意命名预设 YAML（初始仅含 _example.yaml.tpl）
│   └── README.md
└── rules/
    ├── sichuan_blood.yaml           # 完整细化的四川血战到底规则配方
    └── standard_simple.yaml         # 大众推倒胡规则配方

prompt/
├── decision_system.md               # 默认中性决策系统提示词
├── assist_advisor.md                # 人工军师提示词
├── personas/                        # 【后期扩展槽】放自定义人设 YAML，默认无强制预设
│   └── README.md
└── speech_banks/                    # 【发言内容槽】外部化发言文本库（彻底移除 Python 硬编码台词）
    ├── default.yaml                 # 极简中性默认发言库（用于离线/Mock 演示或 Few-shot 语气参考）
    └── README.md
```

- **离线/Mock 与真实 LLM 双通道一致**：
  - 当使用真实 LLM 时：`chat_style_override` + `persona_id` + `custom_utterances`（作为 few-shot 语气参考或允许词库）动态注入该席位 Prompt，随时可换每个 AI 的性格和话术。
  - 当使用离线默认 Mock（无 API Key 测试/演示）时：直接读取该席位的 `custom_utterances` > `speech_bank_id` > `prompt/speech_banks/default.yaml`，彻底消除 Python 代码里的硬编码台词！
- **前端界面对应升级**：
  - 大厅 4 席位初始全部干净展示为 `master` + `AI-1 / AI-2 / AI-3`（或 `AI-1 ~ AI-4`），统一标注 `默认设置`。
  - 点击任意席位打开右侧配置抽屉，即可独立：
    1. 切换角色/策略/模型或加载外部命名预设；
    2. 填写本席位的「自定义决策提示词覆盖」；
    3. （实时 LLM 开启发言时）选择发言库 / 人设，或直接在文本框中**逐行编辑本席位的自定义发言风格与发言内容**，立即生效！
  - 大厅同时提供「⚙ 规则细项装配」抽屉，按 5 个分组清晰展示四川血战到底的全部细项开关与番数，支持一键恢复默认或实时定制本局规则。

---

## 三、工程级详细实施蓝图

### 3.1 配置文件结构设计（具体落盘形态）

#### (1) `configs/rules/sichuan_blood.yaml`（全量细化版）
```yaml
rule_id: sichuan_blood
display_name: "四川血战到底（108张万条筒）"
description: "108张纯万条筒，支持换三张、定缺、刮风下雨、呼叫转移、血战到底与全项细粒度装配。"
tile_set: tiles_108_suits
setup_phases:
  - swap_three
  - ding_que
action_rules: sichuan_peng_gang_only
win_validator: sichuan_missing_suit_validator
scoring: sichuan_blood_scoring
round_flow: blood_battle_until_one_left
options:
  # 一、开局装配
  enable_swap_three: true
  swap_three_mode: "same_suit"            # same_suit | any_suit
  swap_three_direction: "random"          # random | clockwise | counterclockwise | opposite
  enable_ding_que: true
  must_discard_missing_first: true

  # 二、行牌响应
  allow_chi: false
  allow_multi_hu: true
  enable_pass_hu_lock: true
  pass_hu_lock_scope: "same_turn"         # same_turn | same_tile
  allow_rob_gang: true
  gang_requires_non_missing: true

  # 三、胡牌与番型
  base_score: 1
  initial_points: 100
  max_fan: 16                             # 0=不封顶，常见 8/16/32/64
  zimo_rule: "add_fan"                    # add_fan(×2) | add_base(+1底) | none
  gang_shang_hua_rule: "as_zimo"          # as_zimo(三家赔) | as_dianpao(点杠包赔)
  call_transfer: true                     # 呼叫转移（杠上炮转杠钱）
  fan_rules:
    seven_pairs: { enabled: true, fan: 2 }
    qing_yi_se: { enabled: true, fan: 2 }
    dui_dui_hu: { enabled: true, fan: 1 }
    dai_yao_jiu: { enabled: true, fan: 2 }
    jiang_dui: { enabled: true, fan: 3 }
    jin_gou_diao: { enabled: true, fan: 1 }
    men_qing: { enabled: false, fan: 1 }
    zhong_zhang: { enabled: false, fan: 1 }
    gen: { enabled: true, fan: 1 }
    tian_di_hu: { enabled: true, fan: 3 }
    haidi: { enabled: true, fan: 1 }

  # 四、刮风下雨（即时杠钱）
  enable_gang_scoring: true
  dian_gang_points: 2
  gua_feng_points: 1
  xia_yu_points: 2
  gua_feng_immediate_only: false

  # 五、血战与流局结算
  blood_battle_mode: "until_one_left"     # until_one_left | single_win
  check_flower_pig: true
  check_ting: true
  enable_tui_shui: true
```

#### (2) `configs/ai_defaults.yaml`（全局中性默认）
```yaml
default_scripted_strategy: "greedy_shanten"
default_llm_profile: "mock_demo"
default_chat_enabled: false
default_persona_id: null
default_speech_bank_id: "default"
default_chat_cooldown_turns: 2
default_chat_max_chars: 45
default_human_name: "master"
default_ai_names: ["AI-1", "AI-2", "AI-3", "AI-4"]
```

#### (3) `prompt/speech_banks/default.yaml`（外部化发言内容库，零硬编码）
```yaml
bank_id: "default"
name: "默认中性发言"
description: "无特定人设的简洁中性牌桌短语；后期可复制此文件并按席位绑定。"
utterances:
  - "轮到我了，思考一下。"
  - "这张先出了。"
  - "局势有点意思。"
  - "稳一手，继续看牌。"
```

---

### 3.2 关键边界规则精确定义

1. **呼叫转移 (`call_transfer: true`)**：
   - 当某玩家刚刚完成一次杠牌并收了杠钱（记录为 `last_gang_record`），紧接着摸补牌后打出的那张牌被点炮（`gang_shang_pao`）：
     - 若为一炮单响：将 `last_gang_record` 的净杠钱总额，从点炮者转移给胡牌者（`reason="call_transfer"`），同时标记该 `gang_record["transferred"] = True`（流局退税不再重复退）。
     - 若为一炮多响：由点炮者将杠钱均分或全额按顺位给首位胡牌者（按成都常见规范：**顺位第一家胡牌者**获得呼叫转移杠钱，保证严格零和）。
2. **杠上开花包赔 (`gang_shang_hua_rule: "as_dianpao"`)**：
   - 若本次杠为**点杠（明杠）**，且杠后补牌直接自摸（`gang_shang_hua`），当 `gang_shang_hua_rule == "as_dianpao"` 时，不收三家钱，改由**放明杠者一人按点炮包赔**（严格零和）。若是暗杠或补杠开花，仍按自摸三家赔付。
3. **补杠即时刮风 (`gua_feng_immediate_only: true`)**：
   - 仅当本次补杠的牌等于刚刚摸到的 `drawn_tile` 时收取刮风杠钱；若是之前手里捏着的“回头补杠”，则合法成杠+补牌但不收刮风钱。
4. **过胡锁精细控制 (`enable_pass_hu_lock` + `pass_hu_lock_scope`)**：
   - `enable_pass_hu_lock=false`：不锁过胡。
   - `pass_hu_lock_scope="same_turn"`：弃胡后锁至自己下次摸牌/出牌。
   - `pass_hu_lock_scope="same_tile"`：仅记录 `missed_win_tiles[seat]` 集合，弃胡某张牌后同巡内仅对该张牌禁胡，他人打另一张可胡牌仍可胡。
5. **自动装配联动约束 (`RuleAssembler.assemble_with_overrides`)**：
   - `enable_swap_three=false` -> 动态剔除 `swap_three` 开局阶段。
   - `enable_ding_que=false` -> 动态剔除 `ding_que` 开局阶段，且自动强制关闭 `must_discard_missing_first=false`、`check_flower_pig=false`、`gang_requires_non_missing=false`。
   - `blood_battle_mode="single_win"` -> 动态替换 `round_flow` 为 `single_win_ends_round`。

---

### 3.3 文件改动清单（后端 + 前端）

| 层级 | 文件 | 变更内容 |
| :--- | :--- | :--- |
| 配置资产 | `configs/rules/sichuan_blood.yaml` | 补全 5 大维度全部细项默认配置 |
| 配置资产 | `configs/ai_defaults.yaml` | 新建：全局中性默认 AI 设置 |
| 配置资产 | `configs/ai_presets/README.md` | 新建：命名 AI 预设热扩展目录与模板说明 |
| Prompt 资产 | `prompt/personas/README.md` | 新建：外部人设热扩展目录说明（原 `chat_personas.yaml` 保留为可选兼容，默认不强绑） |
| Prompt 资产 | `prompt/speech_banks/default.yaml` | 新建：中性发言内容库，移除 Python 内硬编码台词 |
| 后端规则 | `backend/src/majiang/rules/options.py` | 新建：`SichuanRuleOptions` 强类型模型 + 前端自描述 Schema 导出器 |
| 后端规则 | `backend/src/majiang/rules/assembler.py` | 新增 `assemble_with_overrides()` 与联动规则自动裁剪/校验 |
| 后端规则 | `backend/src/majiang/rules/components/sichuan.py` | 全面接入 26+ 细分选项（任意三张、方向、过胡锁作用域、呼叫转移、自摸加底/加番、杠花包赔、门清/中张/地胡、即时刮风等） |
| 后端引擎 | `backend/src/majiang/core/engine.py` | 传递 `last_gang_from_seat`、`last_gang_record`、`allow_rob_gang`、`drawn_tile`（支持地胡、即时刮风、呼叫转移与杠花包赔） |
| 后端 AI | `backend/src/majiang/players/realtime_llm/config_loader.py` | 新建：统一加载 `ai_defaults`、动态扫描 `ai_presets/`、`personas/`、`speech_banks/` |
| 后端 AI | `backend/src/majiang/players/realtime_llm/controller.py` | 支持按席位覆写 `decision_prompt_override`、`chat_style_override`、`custom_utterances`、`chat_cooldown_turns` |
| 后端 API | `backend/src/majiang/api/schemas.py` & `session.py` & `app.py` | `/api/meta` 返回规则细项 Schema 与 AI 默认/外部扩展清单；`CreateSessionRequest` 支持 `rule_overrides` 与全插槽 `SeatSpecSchema`；移除 `_build_demo_mock_client` 硬编码台词 |
| 前端 | `frontend/src/types/majiang.ts` & `LobbyPage.tsx` | 默认席位清零为 `master` + `AI-1/2/3`（无预设）；右侧抽屉升级为双 Tab：**「席位与发言插槽」**（含自定义决策提示词/发言风格/发言内容多行编辑）+ **「川麻规则细项装配」**（按 5 组动态渲染） |

---

### 3.4 验收测试矩阵（计划新增 12+ 项测试）

1. **换三张装配**：关闭换三张跳过该阶段；`any_suit` 允许跨花色换 3 张；固定方向（`clockwise` / `opposite`）精准按方向流转。
2. **定缺装配**：关闭定缺后跳过定缺且自动联动关闭查花猪与强打缺门，108 张牌正常胡牌。
3. **过胡锁作用域**：`same_tile` 仅锁同张（换张可胡）；`same_turn` 锁全巡；关闭过胡锁时同张再点可胡。
4. **自摸规则对比**：同一手牌分别测试 `add_fan`（×2）、`add_base`（+1底）、`none` 三种分值准确无误。
5. **呼叫转移**：杠后出牌点炮，验证杠钱全额转移至胡牌者、总分零和、流局退税不重复扣款。
6. **杠上开花包赔**：明杠后自摸在 `as_dianpao` 下由放杠者单人包赔，在 `as_zimo` 下三家共赔。
7. **可选番型开关**：开启/关闭 `men_qing`、`zhong_zhang`、`seven_pairs` 验证番型精准生效与禁用。
8. **刮风下雨细项**：关闭 `enable_gang_scoring` 零杠钱；开启 `gua_feng_immediate_only` 时回头补杠不收钱、现摸补杠收钱。
9. **血战模式切换**：`blood_battle_mode="single_win"` 在首胡后立刻结束本局。
10. **AI 默认归零校验**：默认会话无硬编码人设名，全部走 `ai_defaults.yaml`。
11. **席位独立热替换**：同一桌 4 个 AI 分别配置不同的 `custom_utterances`、`chat_style_override`、`decision_prompt_override`，验证各自严格生效互不串台。
12. **前后端回归**：`ruff check` 0 错误、全量 `pytest` 全绿、前端 `tsc -b && vite build` 0 报错。

---

## 四、实施步骤计划（确认后按序落地）

1. **Step 1**：新建配置与外部资产目录（`ai_defaults.yaml`、`speech_banks/default.yaml`、`ai_presets/`、`personas/`）并升级 `sichuan_blood.yaml`。
2. **Step 2**：实现 `SichuanRuleOptions` + `RuleAssembler.assemble_with_overrides` + 升级 `sichuan.py` 与 `engine.py`。
3. **Step 3**：实现 AI 配置动态加载器 + 席位热插槽覆写 + 清理所有硬编码人设和台词 + 更新 FastAPI 接口。
4. **Step 4**：升级前端 `master_雀弈坊` 大厅的双 Tab 配置抽屉（席位/发言插槽 + 川麻 5 组规则装配）并完成全部测试与构建验证。
