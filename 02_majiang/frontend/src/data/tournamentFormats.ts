export type TournamentFormatId =
  | "M1_playoff_championship"
  | "M2_family_masters"
  | "M3_east_west_derby"
  | "M4_survival_gauntlet"
  | "M5_boss_raid"
  | "M6_variant_showdown"
  | "M7_custom_series";

export type TournamentLayoutKind =
  | "nba_4group"
  | "nba_2conf"
  | "boss_raid"
  | "ironman_3stage"
  | "custom_single";

export interface StageSlotRef {
  stageId: string;
  rank: number; // 1-based
  label: string;
}

export interface StageTemplate {
  stageId: string;
  title: string;
  shortTitle: string;
  zone: "left" | "right" | "center" | "grid";
  isFinals?: boolean;
  isBossStage?: boolean;
  advanceTop: number;
  ruleId: string;
  ruleTag: string;
  ruleOverrides?: Record<string, unknown>;
  /** Fixed 4 strategy IDs if predetermined */
  initialStrategies?: [string, string, string, string];
  /** Dynamic slots filled from completed upstream stages */
  fromStages?: StageSlotRef[];
  /** Optional faction label per seat for 2v2 derby display */
  seatTeams?: Record<string, "海外" | "国产">;
  /** Seed offset to make each stage deterministic & distinct */
  seedOffset: number;
}

export interface TournamentFormatDef {
  id: TournamentFormatId;
  code: string;
  shortName: string;
  name: string;
  tag: string;
  desc: string;
  highlight: string;
  layout: TournamentLayoutKind;
  defaultRoundsPerStage: number;
  stages: StageTemplate[];
}

export interface SpeedPreset {
  id: string;
  label: string;
  shortLabel: string;
  delaySeconds: number;
  desc: string;
}

export const AI_SPEED_PRESETS: SpeedPreset[] = [
  { id: "turbo", label: "极速 0.05s", shortLabel: "极速", delaySeconds: 0.05, desc: "极速流转，快速看完整局走势" },
  { id: "fast", label: "快节奏 0.15s", shortLabel: "快", delaySeconds: 0.15, desc: "紧凑观战，兼顾看牌与效率" },
  { id: "normal", label: "标准 0.40s", shortLabel: "标准", delaySeconds: 0.4, desc: "清晰看清每次摸打碰杠" },
  { id: "slow", label: "慢速 0.80s", shortLabel: "慢速", delaySeconds: 0.8, desc: "适合解说录屏与细节观察" },
  { id: "teach", label: "精析 1.50s", shortLabel: "精析", delaySeconds: 1.5, desc: "逐巡慢放，细看 AI 弃牌博弈" },
];

export const STRATEGY_DISPLAY_META: Record<
  string,
  { label: string; short: string; brandColor: string; faction: "海外" | "国产" | "基线" }
> = {
  "sichuan_v1:claude_sonnet_5_5": {
    label: "Claude Sonnet 5.5",
    short: "Sonnet 5.5",
    brandColor: "#e06d3b",
    faction: "海外",
  },
  "sichuan_v1:claude_fable_5_2": {
    label: "Claude Fable 5.2",
    short: "Fable 5.2",
    brandColor: "#c9386b",
    faction: "海外",
  },
  "sichuan_v1:claude_opus_5_5": {
    label: "Claude Opus 5.5",
    short: "Opus 5.5",
    brandColor: "#9f2a2a",
    faction: "海外",
  },
  "sichuan_v1:gpt_6_2_astra": {
    label: "GPT 6.2 Astra",
    short: "GPT 6.2 Astra",
    brandColor: "#059669",
    faction: "海外",
  },
  "sichuan_v1:gpt_6_2_sol": {
    label: "GPT 6.2 Sol",
    short: "GPT 6.2 Sol",
    brandColor: "#10b981",
    faction: "海外",
  },
  "sichuan_v1:gpt_6_1_sol": {
    label: "GPT 6.1 Sol",
    short: "GPT 6.1 Sol",
    brandColor: "#14b8a6",
    faction: "海外",
  },
  "sichuan_v1:gpt_6_1_terra": {
    label: "GPT 6.1 Terra",
    short: "GPT 6.1 Terra",
    brandColor: "#0d9488",
    faction: "海外",
  },
  "sichuan_v1:gemini_4_neon": {
    label: "Gemini 4 Neon",
    short: "Gemini Neon",
    brandColor: "#7c3aed",
    faction: "海外",
  },
  "sichuan_v1:gemini_4_hydrogen": {
    label: "Gemini 4 Hydrogen",
    short: "Gemini H2",
    brandColor: "#9333ea",
    faction: "海外",
  },
  "sichuan_v1:gemini_4_carbon": {
    label: "Gemini 4 Carbon",
    short: "Gemini Carbon",
    brandColor: "#6d28d9",
    faction: "海外",
  },
  "sichuan_v1:ds_v4_pro": {
    label: "DeepSeek V4 Pro",
    short: "DS V4 Pro",
    brandColor: "#2563eb",
    faction: "国产",
  },
  "sichuan_v1:ds_flash": {
    label: "DeepSeek Flash",
    short: "DS Flash",
    brandColor: "#3b82f6",
    faction: "国产",
  },
  "sichuan_v1:minimax_m3": {
    label: "MiniMax M3",
    short: "MiniMax M3",
    brandColor: "#ef4444",
    faction: "国产",
  },
  "sichuan_v1:glm_5_3": {
    label: "GLM 5.3",
    short: "GLM 5.3",
    brandColor: "#0891b2",
    faction: "国产",
  },
  "sichuan_v1:kimi_k3": {
    label: "Kimi K3",
    short: "Kimi K3",
    brandColor: "#db2777",
    faction: "国产",
  },
  "sichuan_v1:qwen_3_8_max": {
    label: "Qwen 3.8 Max",
    short: "Qwen 3.8",
    brandColor: "#d97706",
    faction: "国产",
  },
  greedy_shanten: {
    label: "贪心向听 (基线)",
    short: "贪心向听",
    brandColor: "#64748b",
    faction: "基线",
  },
  balanced_defensive: {
    label: "攻守平衡 (基线)",
    short: "攻守平衡",
    brandColor: "#475569",
    faction: "基线",
  },
  random_valid: {
    label: "随机出牌 (基线)",
    short: "随机基线",
    brandColor: "#94a3b8",
    faction: "基线",
  },
};

export function getStrategyMeta(strategyId: string) {
  const hit = STRATEGY_DISPLAY_META[strategyId];
  if (hit) return hit;
  const clean = strategyId.replace(/^sichuan_v1:/, "");
  return {
    label: clean,
    short: clean,
    brandColor: "#64748b",
    faction: "基线" as const,
  };
}

export const TOURNAMENT_FORMATS: TournamentFormatDef[] = [
  {
    id: "M1_playoff_championship",
    code: "M1",
    shortName: "16强季后赛",
    name: "16 强四组晋级季后赛",
    tag: "4组→总决赛",
    desc: "全库 16 大 AI 策略（含全新 GPT 6.2/6.1 三强）分为 ABCD 四大分区轮换小组赛，各组头名会师中央总决赛争夺总雀王。",
    highlight: "全 16 策略满编 · NBA 对称对阵图",
    layout: "nba_4group",
    defaultRoundsPerStage: 4,
    stages: [
      {
        stageId: "group_a",
        title: "A 组 · 海外旗舰死斗组",
        shortTitle: "A组",
        zone: "left",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "标准血战",
        initialStrategies: [
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:claude_fable_5_2",
          "sichuan_v1:gemini_4_neon",
        ],
        seedOffset: 1001,
      },
      {
        stageId: "group_b",
        title: "B 组 · 国产顶尖主力组",
        shortTitle: "B组",
        zone: "left",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "标准血战",
        initialStrategies: [
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:minimax_m3",
          "sichuan_v1:glm_5_3",
          "sichuan_v1:kimi_k3",
        ],
        seedOffset: 1101,
      },
      {
        stageId: "group_c",
        title: "C 组 · GPT/Claude 新锐组",
        shortTitle: "C组",
        zone: "right",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "标准血战",
        initialStrategies: [
          "sichuan_v1:gpt_6_2_sol",
          "sichuan_v1:gpt_6_1_sol",
          "sichuan_v1:gpt_6_1_terra",
          "sichuan_v1:claude_opus_5_5",
        ],
        seedOffset: 1201,
      },
      {
        stageId: "group_d",
        title: "D 组 · 国产/Gemini 突围组",
        shortTitle: "D组",
        zone: "right",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "标准血战",
        initialStrategies: [
          "sichuan_v1:ds_flash",
          "sichuan_v1:qwen_3_8_max",
          "sichuan_v1:gemini_4_hydrogen",
          "sichuan_v1:gemini_4_carbon",
        ],
        seedOffset: 1301,
      },
      {
        stageId: "finals",
        title: "巅峰四强总决赛",
        shortTitle: "总决赛",
        zone: "center",
        isFinals: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "标准血战 · 夺冠战",
        fromStages: [
          { stageId: "group_a", rank: 1, label: "A 组头名" },
          { stageId: "group_b", rank: 1, label: "B 组头名" },
          { stageId: "group_c", rank: 1, label: "C 组头名" },
          { stageId: "group_d", rank: 1, label: "D 组头名" },
        ],
        seedOffset: 1901,
      },
    ],
  },
  {
    id: "M2_family_masters",
    code: "M2",
    shortName: "四大家族",
    name: "四大家族族长争霸赛",
    tag: "族长会师",
    desc: "GPT 四强 / Claude 家族 / Gemini 家族 / 国产四强各自同门内战决出族长，四位族长会师中央总决赛决出最强阵营。",
    highlight: "GPT 4 模型同台内战 · 族长会师",
    layout: "nba_4group",
    defaultRoundsPerStage: 4,
    stages: [
      {
        stageId: "fam_gpt",
        title: "OpenAI / GPT 家族内战",
        shortTitle: "GPT 家族",
        zone: "left",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "同门德比",
        initialStrategies: [
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:gpt_6_2_sol",
          "sichuan_v1:gpt_6_1_sol",
          "sichuan_v1:gpt_6_1_terra",
        ],
        seedOffset: 2001,
      },
      {
        stageId: "fam_claude",
        title: "Anthropic / Claude 家族内战",
        shortTitle: "Claude 家族",
        zone: "left",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "同门德比",
        initialStrategies: [
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_fable_5_2",
          "sichuan_v1:claude_opus_5_5",
          "greedy_shanten",
        ],
        seedOffset: 2101,
      },
      {
        stageId: "fam_gemini",
        title: "Google / Gemini 家族内战",
        shortTitle: "Gemini 家族",
        zone: "right",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "同门德比",
        initialStrategies: [
          "sichuan_v1:gemini_4_neon",
          "sichuan_v1:gemini_4_hydrogen",
          "sichuan_v1:gemini_4_carbon",
          "balanced_defensive",
        ],
        seedOffset: 2201,
      },
      {
        stageId: "fam_cn",
        title: "国产大模型四强内战",
        shortTitle: "国产四强",
        zone: "right",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "国产德比",
        initialStrategies: [
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:minimax_m3",
          "sichuan_v1:glm_5_3",
          "sichuan_v1:kimi_k3",
        ],
        seedOffset: 2301,
      },
      {
        stageId: "fam_finals",
        title: "四大家族族长总决赛",
        shortTitle: "族长决战",
        zone: "center",
        isFinals: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "标准血战 · 族长决战",
        fromStages: [
          { stageId: "fam_gpt", rank: 1, label: "GPT 族长" },
          { stageId: "fam_claude", rank: 1, label: "Claude 族长" },
          { stageId: "fam_gemini", rank: 1, label: "Gemini 族长" },
          { stageId: "fam_cn", rank: 1, label: "国产盟主" },
        ],
        seedOffset: 2901,
      },
    ],
  },
  {
    id: "M3_east_west_derby",
    code: "M3",
    shortName: "中外德比",
    name: "中外巅峰 2v2 阵营德比",
    tag: "东西部决赛",
    desc: "仿 NBA 东西部决赛：海外全明星 4 强选出前 2、国产全明星 4 强选出前 2，最终 2v2 混桌正面对决！",
    highlight: "海外双雄 vs 国产双强 · 阵营总分",
    layout: "nba_2conf",
    defaultRoundsPerStage: 4,
    stages: [
      {
        stageId: "conf_overseas",
        title: "西部决赛 · 海外全明星选拔",
        shortTitle: "海外选拔",
        zone: "left",
        advanceTop: 2,
        ruleId: "sichuan_blood",
        ruleTag: "前2晋级",
        initialStrategies: [
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:claude_fable_5_2",
          "sichuan_v1:gemini_4_neon",
        ],
        seedOffset: 3001,
      },
      {
        stageId: "conf_domestic",
        title: "东部决赛 · 国产全明星选拔",
        shortTitle: "国产选拔",
        zone: "right",
        advanceTop: 2,
        ruleId: "sichuan_blood",
        ruleTag: "前2晋级",
        initialStrategies: [
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:minimax_m3",
          "sichuan_v1:glm_5_3",
          "sichuan_v1:kimi_k3",
        ],
        seedOffset: 3101,
      },
      {
        stageId: "derby_finals",
        title: "中外 2v2 巅峰总决赛",
        shortTitle: "中外总决赛",
        zone: "center",
        isFinals: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "2v2 混桌决战",
        fromStages: [
          { stageId: "conf_overseas", rank: 1, label: "海外一号种子" },
          { stageId: "conf_domestic", rank: 1, label: "国产一号种子" },
          { stageId: "conf_overseas", rank: 2, label: "海外二号种子" },
          { stageId: "conf_domestic", rank: 2, label: "国产二号种子" },
        ],
        seedOffset: 3901,
      },
    ],
  },
  {
    id: "M4_survival_gauntlet",
    code: "M4",
    shortName: "末位大逃杀",
    name: "8 强末位淘汰大逃杀",
    tag: "8→4→冠军",
    desc: "上下半区双桌残酷淘汰（每桌后 2 名立即出局），幸存前 4 名直接进入血战总决赛一锤定音。",
    highlight: "残酷 50% 淘汰率 · 高压突围",
    layout: "nba_2conf",
    defaultRoundsPerStage: 4,
    stages: [
      {
        stageId: "surv_upper",
        title: "上半区大逃杀（淘汰后 2）",
        shortTitle: "上半区",
        zone: "left",
        advanceTop: 2,
        ruleId: "sichuan_blood",
        ruleTag: "前2晋级",
        initialStrategies: [
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:minimax_m3",
          "sichuan_v1:glm_5_3",
        ],
        seedOffset: 4001,
      },
      {
        stageId: "surv_lower",
        title: "下半区大逃杀（淘汰后 2）",
        shortTitle: "下半区",
        zone: "right",
        advanceTop: 2,
        ruleId: "sichuan_blood",
        ruleTag: "前2晋级",
        initialStrategies: [
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:claude_fable_5_2",
          "sichuan_v1:gpt_6_2_sol",
          "sichuan_v1:gemini_4_neon",
        ],
        seedOffset: 4101,
      },
      {
        stageId: "surv_finals",
        title: "大逃杀四强终局战",
        shortTitle: "终局决战",
        zone: "center",
        isFinals: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "最终吃鸡",
        fromStages: [
          { stageId: "surv_upper", rank: 1, label: "上半区第1" },
          { stageId: "surv_lower", rank: 1, label: "下半区第1" },
          { stageId: "surv_upper", rank: 2, label: "上半区第2" },
          { stageId: "surv_lower", rank: 2, label: "下半区第2" },
        ],
        seedOffset: 4901,
      },
    ],
  },
  {
    id: "M5_boss_raid",
    code: "M5",
    shortName: "1v3 魔王战",
    name: "1v3 魔王围剿屠龙赛",
    tag: "单挑3冠军",
    desc: "四位顶级挑战者依次单挑 3 个总冠军克隆体（Claude Sonnet 5.5 × 3），比拼极端逆风下的单挑净分与屠龙抗压能力。",
    highlight: "头号屠龙手选拔 · 1 敌 3 极限抗压",
    layout: "boss_raid",
    defaultRoundsPerStage: 4,
    stages: [
      {
        stageId: "boss_1",
        title: "屠龙战 ① · DS V4 Pro 挑战三魔王",
        shortTitle: "DS V4 Pro",
        zone: "grid",
        isBossStage: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "1v3 围剿",
        initialStrategies: [
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_sonnet_5_5",
        ],
        seedOffset: 5001,
      },
      {
        stageId: "boss_2",
        title: "屠龙战 ② · MiniMax M3 挑战三魔王",
        shortTitle: "MiniMax M3",
        zone: "grid",
        isBossStage: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "1v3 围剿",
        initialStrategies: [
          "sichuan_v1:minimax_m3",
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_sonnet_5_5",
        ],
        seedOffset: 5101,
      },
      {
        stageId: "boss_3",
        title: "屠龙战 ③ · GPT 6.2 Astra 挑战三魔王",
        shortTitle: "GPT 6.2 Astra",
        zone: "grid",
        isBossStage: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "1v3 围剿",
        initialStrategies: [
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_sonnet_5_5",
        ],
        seedOffset: 5201,
      },
      {
        stageId: "boss_4",
        title: "屠龙战 ④ · Claude Fable 挑战三魔王",
        shortTitle: "Fable 5.2",
        zone: "grid",
        isBossStage: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "1v3 围剿",
        initialStrategies: [
          "sichuan_v1:claude_fable_5_2",
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:claude_sonnet_5_5",
        ],
        seedOffset: 5301,
      },
    ],
  },
  {
    id: "M6_variant_showdown",
    code: "M6",
    shortName: "规则铁人赛",
    name: "规则突变三项全能铁人赛",
    tag: "无封顶+速决",
    desc: "同一组四强连续征战三大赛场：无封顶豪赌局（刮风下雨加倍）→ 一胡即止速决局 → 标准血战收官，三场总分决出全能规则王。",
    highlight: "无封顶豪赌 · 一胡即止 · 标准血战",
    layout: "ironman_3stage",
    defaultRoundsPerStage: 4,
    stages: [
      {
        stageId: "var_uncapped",
        title: "赛场 A · 无封顶豪赌局",
        shortTitle: "无封顶豪赌",
        zone: "grid",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "无封顶 · 杠钱翻倍",
        ruleOverrides: {
          max_fan: 0,
          dian_gang_points: 4,
          gua_feng_points: 2,
          xia_yu_points: 4,
        },
        initialStrategies: [
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:minimax_m3",
        ],
        seedOffset: 6001,
      },
      {
        stageId: "var_single_win",
        title: "赛场 B · 一胡即止速决局",
        shortTitle: "一胡即止",
        zone: "grid",
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "抢第一胡",
        ruleOverrides: {
          blood_battle_mode: "single_win",
        },
        initialStrategies: [
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:minimax_m3",
        ],
        seedOffset: 6101,
      },
      {
        stageId: "var_standard",
        title: "赛场 C · 标准血战决胜局",
        shortTitle: "标准血战",
        zone: "grid",
        isFinals: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "标准血战 · 总分收官",
        initialStrategies: [
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:minimax_m3",
        ],
        seedOffset: 6201,
      },
    ],
  },
  {
    id: "M7_custom_series",
    code: "M7",
    shortName: "自选系列赛",
    name: "自定义 4P 快速系列赛",
    tag: "4席自由配",
    desc: "自由挑选任意 4 位 AI 模型策略、规则变体与局数，支持座次轮换、逐局慢模拟观战与一键快算战报。",
    highlight: "支持厂商→模型二级联动自由选将",
    layout: "custom_single",
    defaultRoundsPerStage: 4,
    stages: [
      {
        stageId: "custom_main",
        title: "自定义 4 强系列赛",
        shortTitle: "主赛场",
        zone: "center",
        isFinals: true,
        advanceTop: 1,
        ruleId: "sichuan_blood",
        ruleTag: "自定义规则",
        initialStrategies: [
          "sichuan_v1:claude_sonnet_5_5",
          "sichuan_v1:gpt_6_2_astra",
          "sichuan_v1:ds_v4_pro",
          "sichuan_v1:minimax_m3",
        ],
        seedOffset: 7001,
      },
    ],
  },
];

export function getTournamentFormat(id: TournamentFormatId): TournamentFormatDef {
  return TOURNAMENT_FORMATS.find((f) => f.id === id) ?? TOURNAMENT_FORMATS[0];
}
