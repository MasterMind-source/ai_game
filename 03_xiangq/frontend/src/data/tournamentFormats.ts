export type TournamentFormatId =
  | "M1_playoff_championship"
  | "M2_family_masters"
  | "M3_east_west_derby"
  | "M4_darkhorse_cup"
  | "M5_boss_raid"
  | "M6_custom_8"
  | "M7_batch_report";

export interface ModelDisplayMeta {
  short: string;
  label: string;
  color: string;
  faction: "海外" | "国产" | "标尺";
}

export const MODEL_DISPLAY_META: Record<string, ModelDisplayMeta> = {
  gemini_4_neon: { short: "G4-Neon", label: "Gemini 4 Neon", color: "#8b5cf6", faction: "海外" },
  gemini_4_hydrogen: { short: "G4-Hydro", label: "Gemini 4 Hydrogen", color: "#a855f7", faction: "海外" },
  gemini_4_carbon: { short: "G4-Carbon", label: "Gemini 4 Carbon", color: "#7c3aed", faction: "海外" },
  gpt_6_2_astra: { short: "GPT6.2-A", label: "GPT 6.2 Astra", color: "#10b981", faction: "海外" },
  gpt_6_2_sol: { short: "GPT6.2-S", label: "GPT 6.2 Sol", color: "#14b8a6", faction: "海外" },
  gpt_6_1_terra: { short: "GPT6.1-T", label: "GPT 6.1 Terra", color: "#0d9488", faction: "海外" },
  claude_opus_5_5: { short: "Opus 5.5", label: "Claude Opus 5.5", color: "#d97706", faction: "海外" },
  claude_fable_5_2: { short: "Fable 5.2", label: "Claude Fable 5.2", color: "#ea580c", faction: "海外" },
  claude_sonnet_5_5: { short: "Sonnet 5.5", label: "Claude Sonnet 5.5", color: "#f59e0b", faction: "海外" },
  glm_5_3: { short: "GLM-5.3", label: "智谱 GLM 5.3", color: "#06b6d4", faction: "国产" },
  ds_flash: { short: "DS-Flash", label: "DeepSeek Flash", color: "#3b82f6", faction: "国产" },
  ds_v4_pro: { short: "DS-V4", label: "DeepSeek V4 Pro", color: "#2563eb", faction: "国产" },
  doubao_seed_2_1_turbo: { short: "豆包Turbo", label: "豆包 Seed 2.1 Turbo", color: "#ec4899", faction: "国产" },
  doubao_seed_2_1_pro: { short: "豆包Pro", label: "豆包 Seed 2.1 Pro", color: "#db2777", faction: "国产" },
  qwen_3_8_max: { short: "Qwen-3.8", label: "通义 Qwen 3.8 Max", color: "#f97316", faction: "国产" },
  minimax_m3: { short: "MiniMax", label: "MiniMax M3", color: "#ef4444", faction: "国产" },
  kimi_k3: { short: "Kimi-K3", label: "Kimi K3", color: "#e11d48", faction: "国产" },
  baseline_ab_d3: { short: "AB-D3", label: "AlphaBeta-D3 标尺", color: "#64748b", faction: "标尺" },
  baseline_greedy: { short: "贪心标尺", label: "子力贪心标尺", color: "#64748b", faction: "标尺" },
  baseline_random: { short: "随机标尺", label: "随机合法标尺", color: "#64748b", faction: "标尺" },
};

export function getModelMeta(id: string | null | undefined): ModelDisplayMeta {
  if (!id) {
    return { short: "待晋级", label: "待上一轮胜者", color: "#64748b", faction: "标尺" };
  }
  return (
    MODEL_DISPLAY_META[id] ?? {
      short: id.length > 10 ? `${id.slice(0, 9)}…` : id,
      label: id,
      color: "#94a3b8",
      faction: "标尺",
    }
  );
}

export interface TournamentFormatMeta {
  id: TournamentFormatId;
  code: string;
  title: string;
  badge: string;
  subtitle: string;
  leftTitle?: string;
  rightTitle?: string;
  finalsTitle?: string;
}

export const TOURNAMENT_FORMATS: TournamentFormatMeta[] = [
  {
    id: "M1_playoff_championship",
    code: "M1",
    title: "八强总冠军季后赛",
    badge: "8强争霸",
    subtitle: "天梯前 8 蛇形落位（1v8 / 4v5 / 2v7 / 3v6），三轮单败决出总冠军",
    leftTitle: "上半区",
    rightTitle: "下半区",
    finalsTitle: "象弈总决赛",
  },
  {
    id: "M2_family_masters",
    code: "M2",
    title: "八大厂牌大师杯",
    badge: "厂牌德比",
    subtitle: "Gemini / GPT / Claude / GLM / DeepSeek / 豆包 / Qwen / MiniMax 各派 1 号代表决战",
    leftTitle: "海外厂牌半区",
    rightTitle: "国产厂牌半区",
    finalsTitle: "最强厂牌总决赛",
  },
  {
    id: "M3_east_west_derby",
    code: "M3",
    title: "中外阵营巅峰杯",
    badge: "中外对抗",
    subtitle: "海外四强内战决出西王 vs 国产四强内战决出东王，最终会师巅峰总决赛",
    leftTitle: "海外四强半区",
    rightTitle: "国产四强半区",
    finalsTitle: "中外巅峰总决赛",
  },
  {
    id: "M4_darkhorse_cup",
    code: "M4",
    title: "下克上黑马挑战杯",
    badge: "新锐混战",
    subtitle: "避开前 4 顶尖种子，由中游强手 + AB-D3 标尺争夺「年度最强黑马」",
    leftTitle: "黑马上半区",
    rightTitle: "黑马下半区",
    finalsTitle: "黑马之王决赛",
  },
  {
    id: "M5_boss_raid",
    code: "M5",
    title: "大魔王守擂车轮战",
    badge: "4关攻擂",
    subtitle: "榜首大魔王 G4-Neon 坐镇守擂，排名 2~5 强手依次执红攻擂挑战",
  },
  {
    id: "M6_custom_8",
    code: "M6",
    title: "自定义八强锦标赛",
    badge: "8席自选",
    subtitle: "参考八强季后赛模板，按大类/小类自由编排全部 8 个参赛席位",
    leftTitle: "自定义上半区",
    rightTitle: "自定义下半区",
    finalsTitle: "自定义总决赛",
  },
  {
    id: "M7_batch_report",
    code: "M7",
    title: "大样本锦标赛战报",
    badge: "M1–M7",
    subtitle: "查看后端 7 大模块批量模拟统计、天梯升降级与时间灵敏度数据",
  },
];
