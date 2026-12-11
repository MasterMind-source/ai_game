import React from "react";
import type { SeatSpec } from "../types/majiang";

export type BrandFamily =
  | "claude"
  | "deepseek"
  | "gemini"
  | "openai"
  | "minimax"
  | "glm"
  | "kimi"
  | "qwen"
  | "human"
  | "builtin";

export type WinEffectTheme =
  | "claude_sunburst"
  | "claude_slash"
  | "claude_seal"
  | "deepseek_pulse"
  | "gemini_prism"
  | "gemini_thunder"
  | "openai_matrix"
  | "minimax_wave"
  | "glm_crystal"
  | "kimi_lunar"
  | "qwen_star"
  | "classic_gold";

export interface TileBackTheme {
  bg: string;
  border: string;
  edge: string;
  innerBorder: string;
  family: BrandFamily;
  logoTint: string;
}

export interface AIBrandProfile {
  key: string;
  family: BrandFamily;
  shortName: string;
  tierBadge: string;
  accent: string;
  accentLight: string;
  accentDark: string;
  badgeBg: string;
  badgeText: string;
  glowRgba: string;
  tileBack: TileBackTheme;
  winEffect: WinEffectTheme;
  winTagline: string;
}

const PROFILES: Record<string, AIBrandProfile> = {
  claude_sonnet_5_5: {
    key: "claude_sonnet_5_5",
    family: "claude",
    shortName: "Claude Sonnet 5.5",
    tierBadge: "SONNET",
    accent: "#e06d3b",
    accentLight: "#fff3ec",
    accentDark: "#9a3b14",
    badgeBg: "#e06d3b",
    badgeText: "#ffffff",
    glowRgba: "rgba(224, 109, 59, 0.58)",
    tileBack: {
      bg: "linear-gradient(145deg, #f08a56 0%, #d45d2a 68%, #9c3d15 100%)",
      border: "#ffd2b8",
      edge: "#d45d2a",
      innerBorder: "rgba(255, 232, 214, 0.45)",
      family: "claude",
      logoTint: "rgba(255, 245, 235, 0.72)",
    },
    winEffect: "claude_sunburst",
    winTagline: "星芒辉映 · 稳健制胜",
  },
  claude_fable_5_2: {
    key: "claude_fable_5_2",
    family: "claude",
    shortName: "Claude Fable 5.2",
    tierBadge: "FABLE",
    accent: "#c9386b",
    accentLight: "#fff0f5",
    accentDark: "#831843",
    badgeBg: "#c9386b",
    badgeText: "#ffffff",
    glowRgba: "rgba(201, 56, 107, 0.58)",
    tileBack: {
      bg: "linear-gradient(145deg, #e55c8a 0%, #be2a5d 68%, #831843 100%)",
      border: "#fbcfe8",
      edge: "#be2a5d",
      innerBorder: "rgba(255, 224, 238, 0.45)",
      family: "claude",
      logoTint: "rgba(255, 240, 246, 0.72)",
    },
    winEffect: "claude_slash",
    winTagline: "玫瑰金芒 · 疾风抢胡",
  },
  claude_opus_5_5: {
    key: "claude_opus_5_5",
    family: "claude",
    shortName: "Claude Opus 5.5",
    tierBadge: "OPUS",
    accent: "#9f2a2a",
    accentLight: "#fef2f2",
    accentDark: "#5f1313",
    badgeBg: "#9f2a2a",
    badgeText: "#ffffff",
    glowRgba: "rgba(159, 42, 42, 0.55)",
    tileBack: {
      bg: "linear-gradient(145deg, #b83b3b 0%, #8f1d1d 68%, #5e1111 100%)",
      border: "#fecaca",
      edge: "#8f1d1d",
      innerBorder: "rgba(254, 215, 215, 0.4)",
      family: "claude",
      logoTint: "rgba(255, 238, 238, 0.68)",
    },
    winEffect: "claude_seal",
    winTagline: "赤印沉落 · 重剑无锋",
  },
  ds_v4_pro: {
    key: "ds_v4_pro",
    family: "deepseek",
    shortName: "DeepSeek V4 Pro",
    tierBadge: "V4 PRO",
    accent: "#2563eb",
    accentLight: "#eff6ff",
    accentDark: "#1e3a8a",
    badgeBg: "#2563eb",
    badgeText: "#ffffff",
    glowRgba: "rgba(37, 99, 235, 0.6)",
    tileBack: {
      bg: "linear-gradient(145deg, #4b86ff 0%, #2258d9 68%, #163a99 100%)",
      border: "#bfdbfe",
      edge: "#2258d9",
      innerBorder: "rgba(219, 234, 254, 0.45)",
      family: "deepseek",
      logoTint: "rgba(239, 246, 255, 0.78)",
    },
    winEffect: "deepseek_pulse",
    winTagline: "深海鲸跃 · 极速破局",
  },
  ds_flash: {
    key: "ds_flash",
    family: "deepseek",
    shortName: "DeepSeek Flash",
    tierBadge: "FLASH",
    accent: "#0284c7",
    accentLight: "#f0f9ff",
    accentDark: "#0c4a6e",
    badgeBg: "#0284c7",
    badgeText: "#ffffff",
    glowRgba: "rgba(2, 132, 199, 0.56)",
    tileBack: {
      bg: "linear-gradient(145deg, #38bdf8 0%, #0284c7 68%, #075985 100%)",
      border: "#bae6fd",
      edge: "#0284c7",
      innerBorder: "rgba(224, 242, 254, 0.45)",
      family: "deepseek",
      logoTint: "rgba(240, 249, 255, 0.75)",
    },
    winEffect: "deepseek_pulse",
    winTagline: "沧澜闪击 · 迅疾听牌",
  },
  gemini_4_neon: {
    key: "gemini_4_neon",
    family: "gemini",
    shortName: "Gemini 4 Neon",
    tierBadge: "NEON",
    accent: "#8b5cf6",
    accentLight: "#f5f3ff",
    accentDark: "#4c1d95",
    badgeBg: "#7c3aed",
    badgeText: "#ffffff",
    glowRgba: "rgba(139, 92, 246, 0.62)",
    tileBack: {
      bg: "linear-gradient(145deg, #a78bfa 0%, #7c3aed 65%, #4c1d95 100%)",
      border: "#ddd6fe",
      edge: "#7c3aed",
      innerBorder: "rgba(237, 233, 254, 0.48)",
      family: "gemini",
      logoTint: "rgba(245, 243, 255, 0.82)",
    },
    winEffect: "gemini_prism",
    winTagline: "双子棱镜 · 高番爆发",
  },
  gemini_4_carbon: {
    key: "gemini_4_carbon",
    family: "gemini",
    shortName: "Gemini 4 Carbon",
    tierBadge: "CARBON",
    accent: "#5b21b6",
    accentLight: "#f3e8ff",
    accentDark: "#1e1b4b",
    badgeBg: "#312e81",
    badgeText: "#f5d0fe",
    glowRgba: "rgba(126, 34, 206, 0.65)",
    tileBack: {
      bg: "linear-gradient(145deg, #4338ca 0%, #2e1065 65%, #111827 100%)",
      border: "#c4b5fd",
      edge: "#3b0764",
      innerBorder: "rgba(196, 181, 253, 0.42)",
      family: "gemini",
      logoTint: "rgba(233, 213, 255, 0.8)",
    },
    winEffect: "gemini_thunder",
    winTagline: "曜石紫雷 · 孤注大番",
  },
  gemini_4_hydrogen: {
    key: "gemini_4_hydrogen",
    family: "gemini",
    shortName: "Gemini 4 Hydro",
    tierBadge: "HYDRO",
    accent: "#0891b2",
    accentLight: "#ecfeff",
    accentDark: "#164e63",
    badgeBg: "#0891b2",
    badgeText: "#ffffff",
    glowRgba: "rgba(8, 145, 178, 0.56)",
    tileBack: {
      bg: "linear-gradient(145deg, #22d3ee 0%, #0891b2 68%, #155e75 100%)",
      border: "#a5f3fc",
      edge: "#0891b2",
      innerBorder: "rgba(207, 250, 254, 0.45)",
      family: "gemini",
      logoTint: "rgba(236, 254, 255, 0.8)",
    },
    winEffect: "gemini_prism",
    winTagline: "星氢流光 · 轻盈听牌",
  },
  gpt_6_1_sol: {
    key: "gpt_6_1_sol",
    family: "openai",
    shortName: "GPT 6.1 Sol",
    tierBadge: "SOL",
    accent: "#0d9488",
    accentLight: "#f0fdfa",
    accentDark: "#115e59",
    badgeBg: "#0d9488",
    badgeText: "#ffffff",
    glowRgba: "rgba(13, 148, 136, 0.6)",
    tileBack: {
      bg: "linear-gradient(145deg, #2dd4bf 0%, #0f766e 68%, #115e59 100%)",
      border: "#99f6e4",
      edge: "#0d9488",
      innerBorder: "rgba(204, 251, 241, 0.48)",
      family: "openai",
      logoTint: "rgba(240, 253, 250, 0.82)",
    },
    winEffect: "openai_matrix",
    winTagline: "翡翠矩阵 · 铁壁精算",
  },
  gpt_6_2_astra: {
    key: "gpt_6_2_astra",
    family: "openai",
    shortName: "GPT 6.2 Astra",
    tierBadge: "6.2 ASTRA",
    accent: "#059669",
    accentLight: "#ecfdf5",
    accentDark: "#065f46",
    badgeBg: "#059669",
    badgeText: "#ffffff",
    glowRgba: "rgba(5, 150, 105, 0.62)",
    tileBack: {
      bg: "linear-gradient(145deg, #34d399 0%, #059669 68%, #064e3b 100%)",
      border: "#a7f3d0",
      edge: "#059669",
      innerBorder: "rgba(209, 250, 229, 0.48)",
      family: "openai",
      logoTint: "rgba(236, 253, 245, 0.84)",
    },
    winEffect: "openai_matrix",
    winTagline: "星辰矩阵 · 深度算路",
  },
  gpt_6_2_sol: {
    key: "gpt_6_2_sol",
    family: "openai",
    shortName: "GPT 6.2 Sol",
    tierBadge: "6.2 SOL",
    accent: "#0f766e",
    accentLight: "#f0fdfa",
    accentDark: "#134e4a",
    badgeBg: "#0f766e",
    badgeText: "#ffffff",
    glowRgba: "rgba(15, 118, 110, 0.62)",
    tileBack: {
      bg: "linear-gradient(145deg, #14b8a6 0%, #0f766e 68%, #134e4a 100%)",
      border: "#99f6e4",
      edge: "#0f766e",
      innerBorder: "rgba(204, 251, 241, 0.48)",
      family: "openai",
      logoTint: "rgba(240, 253, 250, 0.84)",
    },
    winEffect: "openai_matrix",
    winTagline: "耀阳矩阵 · 稳准收官",
  },
  gpt_6_1_terra: {
    key: "gpt_6_1_terra",
    family: "openai",
    shortName: "GPT 6.1 Terra",
    tierBadge: "6.1 TERRA",
    accent: "#15803d",
    accentLight: "#f0fdf4",
    accentDark: "#14532d",
    badgeBg: "#15803d",
    badgeText: "#ffffff",
    glowRgba: "rgba(21, 128, 61, 0.6)",
    tileBack: {
      bg: "linear-gradient(145deg, #4ade80 0%, #15803d 68%, #14532d 100%)",
      border: "#bbf7d0",
      edge: "#15803d",
      innerBorder: "rgba(220, 252, 231, 0.48)",
      family: "openai",
      logoTint: "rgba(240, 253, 244, 0.82)",
    },
    winEffect: "openai_matrix",
    winTagline: "大地矩阵 · 厚积薄发",
  },
  gpt_6_luna: {
    key: "gpt_6_luna",
    family: "openai",
    shortName: "GPT 6 Luna",
    tierBadge: "6 LUNA",
    accent: "#0e7490",
    accentLight: "#ecfeff",
    accentDark: "#164e63",
    badgeBg: "#0e7490",
    badgeText: "#ffffff",
    glowRgba: "rgba(14, 116, 144, 0.6)",
    tileBack: {
      bg: "linear-gradient(145deg, #22d3ee 0%, #0e7490 68%, #164e63 100%)",
      border: "#a5f3fc",
      edge: "#0e7490",
      innerBorder: "rgba(207, 250, 254, 0.48)",
      family: "openai",
      logoTint: "rgba(236, 254, 255, 0.82)",
    },
    winEffect: "openai_matrix",
    winTagline: "皓月矩阵 · 轻灵听胡",
  },
  minimax_m3: {
    key: "minimax_m3",
    family: "minimax",
    shortName: "MiniMax M3",
    tierBadge: "M3",
    accent: "#e11d48",
    accentLight: "#fff1f2",
    accentDark: "#881337",
    badgeBg: "#e11d48",
    badgeText: "#ffffff",
    glowRgba: "rgba(225, 29, 72, 0.62)",
    tileBack: {
      bg: "linear-gradient(145deg, #fb7185 0%, #e11d48 65%, #9f1239 100%)",
      border: "#fecdd3",
      edge: "#e11d48",
      innerBorder: "rgba(255, 228, 230, 0.48)",
      family: "minimax",
      logoTint: "rgba(255, 241, 242, 0.82)",
    },
    winEffect: "minimax_wave",
    winTagline: "赤红音波 · 逆袭屠龙",
  },
  glm_5_3: {
    key: "glm_5_3",
    family: "glm",
    shortName: "GLM 5.3",
    tierBadge: "GLM",
    accent: "#4f46e5",
    accentLight: "#eef2ff",
    accentDark: "#312e81",
    badgeBg: "#4f46e5",
    badgeText: "#ffffff",
    glowRgba: "rgba(79, 70, 229, 0.58)",
    tileBack: {
      bg: "linear-gradient(145deg, #818cf8 0%, #4f46e5 68%, #312e81 100%)",
      border: "#c7d2fe",
      edge: "#4f46e5",
      innerBorder: "rgba(224, 231, 255, 0.45)",
      family: "glm",
      logoTint: "rgba(238, 242, 255, 0.8)",
    },
    winEffect: "glm_crystal",
    winTagline: "智谱晶阵 · 均衡落子",
  },
  kimi_k3: {
    key: "kimi_k3",
    family: "kimi",
    shortName: "Kimi K3",
    tierBadge: "K3",
    accent: "#0ea5e9",
    accentLight: "#f0f9ff",
    accentDark: "#0369a1",
    badgeBg: "#0369a1",
    badgeText: "#ffffff",
    glowRgba: "rgba(14, 165, 233, 0.58)",
    tileBack: {
      bg: "linear-gradient(145deg, #38bdf8 0%, #0369a1 68%, #0c4a6e 100%)",
      border: "#bae6fd",
      edge: "#0284c7",
      innerBorder: "rgba(224, 242, 254, 0.48)",
      family: "kimi",
      logoTint: "rgba(240, 249, 255, 0.82)",
    },
    winEffect: "kimi_lunar",
    winTagline: "月之暗面 · 弦月斩胡",
  },
  qwen_3_8_max: {
    key: "qwen_3_8_max",
    family: "qwen",
    shortName: "Qwen 3.8 Max",
    tierBadge: "QWEN",
    accent: "#9333ea",
    accentLight: "#faf5ff",
    accentDark: "#581c87",
    badgeBg: "#9333ea",
    badgeText: "#ffffff",
    glowRgba: "rgba(147, 51, 234, 0.58)",
    tileBack: {
      bg: "linear-gradient(145deg, #c084fc 0%, #9333ea 68%, #581c87 100%)",
      border: "#e9d5ff",
      edge: "#9333ea",
      innerBorder: "rgba(243, 232, 255, 0.48)",
      family: "qwen",
      logoTint: "rgba(250, 245, 255, 0.82)",
    },
    winEffect: "qwen_star",
    winTagline: "通义星耀 · 紫晶收官",
  },
};

const FALLBACK_SEAT_PALETTES: Array<{
  accent: string;
  accentLight: string;
  accentDark: string;
  tileBack: Omit<TileBackTheme, "family">;
  winEffect: WinEffectTheme;
}> = [
  {
    accent: "#d97706",
    accentLight: "#fffbeb",
    accentDark: "#92400e",
    tileBack: {
      bg: "linear-gradient(145deg, #f59e0b 0%, #b45309 70%, #78350f 100%)",
      border: "#fde68a",
      edge: "#d97706",
      innerBorder: "rgba(254, 243, 199, 0.45)",
      logoTint: "rgba(255, 251, 235, 0.78)",
    },
    winEffect: "classic_gold",
  },
  {
    accent: "#2563eb",
    accentLight: "#eff6ff",
    accentDark: "#1e3a8a",
    tileBack: {
      bg: "linear-gradient(145deg, #60a5fa 0%, #2563eb 70%, #1e40af 100%)",
      border: "#bfdbfe",
      edge: "#2563eb",
      innerBorder: "rgba(219, 234, 254, 0.45)",
      logoTint: "rgba(239, 246, 255, 0.78)",
    },
    winEffect: "deepseek_pulse",
  },
  {
    accent: "#e11d48",
    accentLight: "#fff1f2",
    accentDark: "#881337",
    tileBack: {
      bg: "linear-gradient(145deg, #fb7185 0%, #e11d48 70%, #9f1239 100%)",
      border: "#fecdd3",
      edge: "#e11d48",
      innerBorder: "rgba(255, 228, 230, 0.45)",
      logoTint: "rgba(255, 241, 242, 0.78)",
    },
    winEffect: "minimax_wave",
  },
  {
    accent: "#7c3aed",
    accentLight: "#f5f3ff",
    accentDark: "#4c1d95",
    tileBack: {
      bg: "linear-gradient(145deg, #a78bfa 0%, #7c3aed 70%, #4c1d95 100%)",
      border: "#ddd6fe",
      edge: "#7c3aed",
      innerBorder: "rgba(237, 233, 254, 0.45)",
      logoTint: "rgba(245, 243, 255, 0.78)",
    },
    winEffect: "gemini_prism",
  },
];

function normalizeKey(raw?: string | null): string {
  if (!raw) return "";
  return raw
    .trim()
    .toLowerCase()
    .replace(/^sichuan_v1:/, "")
    .replace(/[\s.-]+/g, "_");
}

function matchProfileFromText(text: string, displayFallback?: string | null): AIBrandProfile | null {
  if (!text) return null;
  if (PROFILES[text]) return PROFILES[text];

  if (text.includes("sonnet")) return PROFILES.claude_sonnet_5_5;
  if (text.includes("fable")) return PROFILES.claude_fable_5_2;
  if (text.includes("opus")) return PROFILES.claude_opus_5_5;
  if (text.includes("claude")) {
    return displayFallback ? { ...PROFILES.claude_sonnet_5_5, shortName: displayFallback } : PROFILES.claude_sonnet_5_5;
  }

  if (text.includes("v4_pro") || text.includes("deepseek_v4") || text.includes("ds_v4")) {
    return PROFILES.ds_v4_pro;
  }
  if (text.includes("ds_flash") || text.includes("deepseek_flash")) {
    return PROFILES.ds_flash;
  }
  if (text.includes("deepseek") || text.startsWith("ds_")) {
    return displayFallback ? { ...PROFILES.ds_v4_pro, shortName: displayFallback } : PROFILES.ds_v4_pro;
  }

  if (text.includes("carbon")) return PROFILES.gemini_4_carbon;
  if (text.includes("hydrogen") || text.includes("hydro")) return PROFILES.gemini_4_hydrogen;
  if (text.includes("neon")) return PROFILES.gemini_4_neon;
  if (text.includes("gemini")) {
    return displayFallback ? { ...PROFILES.gemini_4_neon, shortName: displayFallback } : PROFILES.gemini_4_neon;
  }

  if (text.includes("6_2_astra") || text.includes("gpt_6_2_astra")) {
    return PROFILES.gpt_6_2_astra;
  }
  if (text.includes("6_2_sol") || text.includes("gpt_6_2_sol")) {
    return PROFILES.gpt_6_2_sol;
  }
  if (text.includes("6_1_terra") || text.includes("gpt_6_1_terra")) {
    return PROFILES.gpt_6_1_terra;
  }
  if (text.includes("6_luna") || text.includes("gpt_6_luna")) {
    return PROFILES.gpt_6_luna;
  }
  if (text === "gpt_6_1_sol" || text.includes("gpt_6_1")) {
    return PROFILES.gpt_6_1_sol;
  }
  if (text.includes("gpt") || text.includes("openai")) {
    const cleanLabel = displayFallback?.trim() || text.replace(/_/g, " ").toUpperCase();
    return {
      ...PROFILES.gpt_6_1_sol,
      key: text,
      shortName: cleanLabel,
      tierBadge: "GPT",
    };
  }
  if (text.includes("minimax")) return PROFILES.minimax_m3;
  if (text.includes("glm") || text.includes("zhipu")) return PROFILES.glm_5_3;
  if (text.includes("kimi") || text.includes("moonshot")) return PROFILES.kimi_k3;
  if (text.includes("qwen") || text.includes("tongyi")) return PROFILES.qwen_3_8_max;

  return null;
}

export function resolveBrandProfile(spec?: SeatSpec | null, seatFallback = 0): AIBrandProfile {
  const seatIdx = spec?.seat ?? seatFallback;
  if (spec?.kind === "human") {
    const pal = FALLBACK_SEAT_PALETTES[0];
    return {
      key: "human",
      family: "human",
      shortName: spec.name || "本家玩家",
      tierBadge: "HUMAN",
      accent: pal.accent,
      accentLight: pal.accentLight,
      accentDark: pal.accentDark,
      badgeBg: "#b45309",
      badgeText: "#fffdf7",
      glowRgba: "rgba(217, 119, 6, 0.58)",
      tileBack: { ...pal.tileBack, family: "human" },
      winEffect: "classic_gold",
      winTagline: "妙手成牌 · 亲自收官",
    };
  }

  const candidates = [
    normalizeKey(spec?.strategy_id),
    normalizeKey(spec?.llm_profile),
    normalizeKey(spec?.name),
  ];
  for (const c of candidates) {
    const hit = matchProfileFromText(c, spec?.name);
    if (hit) return hit;
  }

  const pal = FALLBACK_SEAT_PALETTES[seatIdx % FALLBACK_SEAT_PALETTES.length];
  const rawStrat = normalizeKey(spec?.strategy_id);
  const builtinLabel =
    rawStrat === "greedy_shanten"
      ? "牌效贪心"
      : rawStrat === "balanced_defensive"
        ? "攻守平衡"
        : rawStrat === "random_valid"
          ? "随机合法"
          : spec?.name || `AI-${seatIdx}`;

  return {
    key: rawStrat || `seat_${seatIdx}`,
    family: "builtin",
    shortName: builtinLabel,
    tierBadge: "BOT",
    accent: pal.accent,
    accentLight: pal.accentLight,
    accentDark: pal.accentDark,
    badgeBg: pal.accent,
    badgeText: "#ffffff",
    glowRgba: "rgba(217, 119, 6, 0.5)",
    tileBack: { ...pal.tileBack, family: "builtin" },
    winEffect: pal.winEffect,
    winTagline: "稳定收牌 · 精准听胡",
  };
}

export function resolveTableBrands(seats: SeatSpec[]): Record<number, AIBrandProfile> {
  const map: Record<number, AIBrandProfile> = {};
  const usedAccents = new Set<string>();
  for (const s of seats) {
    let prof = resolveBrandProfile(s, s.seat);
    // Guard against identical fallback colors when multiple generic bots share a table
    if (prof.family === "builtin" && usedAccents.has(prof.accent)) {
      const alt =
        FALLBACK_SEAT_PALETTES.find((p) => !usedAccents.has(p.accent)) ??
        FALLBACK_SEAT_PALETTES[s.seat % FALLBACK_SEAT_PALETTES.length];
      prof = {
        ...prof,
        accent: alt.accent,
        accentLight: alt.accentLight,
        accentDark: alt.accentDark,
        badgeBg: alt.accent,
        tileBack: { ...alt.tileBack, family: "builtin" },
        winEffect: alt.winEffect,
      };
    }
    usedAccents.add(prof.accent);
    map[s.seat] = prof;
  }
  return map;
}

/** Crisp official-inspired vector SVG brand logos */
export const BrandLogo: React.FC<{
  family: BrandFamily;
  size?: number;
  color?: string;
  className?: string;
}> = ({ family, size = 22, color = "currentColor", className = "" }) => {
  switch (family) {
    case "claude":
      // Anthropic / Claude iconic 12-ray starburst sparkle
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <g stroke={color} strokeWidth="2.6" strokeLinecap="round">
            <line x1="16" y1="3.5" x2="16" y2="11.5" />
            <line x1="16" y1="20.5" x2="16" y2="28.5" />
            <line x1="3.5" y1="16" x2="11.5" y2="16" />
            <line x1="20.5" y1="16" x2="28.5" y2="16" />
            <line x1="7.2" y1="7.2" x2="12.7" y2="12.7" />
            <line x1="19.3" y1="19.3" x2="24.8" y2="24.8" />
            <line x1="24.8" y1="7.2" x2="19.3" y2="12.7" />
            <line x1="12.7" y1="19.3" x2="7.2" y2="24.8" />
          </g>
          <g stroke={color} strokeWidth="1.9" strokeLinecap="round" opacity="0.88">
            <line x1="11.2" y1="4.8" x2="14.2" y2="11.8" />
            <line x1="17.8" y1="20.2" x2="20.8" y2="27.2" />
            <line x1="27.2" y1="11.2" x2="20.2" y2="14.2" />
            <line x1="11.8" y1="17.8" x2="4.8" y2="20.8" />
          </g>
          <circle cx="16" cy="16" r="2.8" fill={color} />
        </svg>
      );

    case "deepseek":
      // DeepSeek iconic leaping blue whale mark
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <path
            d="M4.5 18.8C4.5 12.2 10 7.8 16.8 8.2C21.6 8.5 25.1 11.4 26.2 15.2C27.5 14.3 28.8 13.4 29.6 12C29.7 15.2 28.6 17.8 26.5 19.3C24.9 22.8 20.5 24.8 14.6 24.8C9.2 24.8 4.5 22.6 4.5 18.8Z"
            fill={color}
          />
          <path
            d="M11.8 16.5C13.6 17.6 16.1 17.7 18.2 16.8"
            stroke="#ffffff"
            strokeWidth="1.8"
            strokeLinecap="round"
            opacity="0.85"
          />
          <circle cx="10.2" cy="14.8" r="1.4" fill="#ffffff" />
          <path
            d="M15.2 7.2C14.8 5.4 13.4 4.2 11.8 3.9M16.4 7.1C17.2 5.2 18.9 4.3 20.6 4.4"
            stroke={color}
            strokeWidth="1.8"
            strokeLinecap="round"
          />
        </svg>
      );

    case "gemini":
      // Google Gemini iconic four-point curved star
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <path
            d="M16 2.5C17.4 10.2 21.8 14.6 29.5 16C21.8 17.4 17.4 21.8 16 29.5C14.6 21.8 10.2 17.4 2.5 16C10.2 14.6 14.6 10.2 16 2.5Z"
            fill={color}
          />
          <circle cx="24.8" cy="7.2" r="1.7" fill={color} opacity="0.72" />
        </svg>
      );

    case "openai":
      // OpenAI iconic 6-petal interlocking geometric blossom
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <g stroke={color} strokeWidth="2.1" strokeLinejoin="round">
            {[0, 60, 120, 180, 240, 300].map((deg) => (
              <g key={deg} transform={`rotate(${deg} 16 16)`}>
                <path d="M16 12.2V5.8C16 4.4 17.2 3.4 18.6 3.7C21.6 4.4 23.6 7.4 22.8 10.4L19.4 13.8" />
              </g>
            ))}
          </g>
          <polygon
            points="16,12.2 19.3,14.1 19.3,17.9 16,19.8 12.7,17.9 12.7,14.1"
            stroke={color}
            strokeWidth="1.6"
            fill="none"
          />
        </svg>
      );

    case "minimax":
      // MiniMax iconic acoustic wave bars
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <rect x="4" y="13" width="3.4" height="6" rx="1.7" fill={color} />
          <rect x="9.3" y="8" width="3.4" height="16" rx="1.7" fill={color} />
          <rect x="14.6" y="4.5" width="3.4" height="23" rx="1.7" fill={color} />
          <rect x="19.9" y="8.5" width="3.4" height="15" rx="1.7" fill={color} />
          <rect x="25.2" y="12.5" width="3.4" height="7" rx="1.7" fill={color} />
        </svg>
      );

    case "glm":
      // Zhipu GLM geometric faceted prism-Z emblem
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <polygon
            points="16,3 27.5,9.5 27.5,22.5 16,29 4.5,22.5 4.5,9.5"
            stroke={color}
            strokeWidth="2.3"
            fill="none"
          />
          <path
            d="M10.5 11.2H21.5L10.8 20.8H21.5"
            stroke={color}
            strokeWidth="2.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );

    case "kimi":
      // Moonshot Kimi iconic crescent moon + orbit star
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <path
            d="M22.8 22.2A10.2 10.2 0 1 1 13.8 5.8A8.3 8.3 0 0 0 22.8 22.2Z"
            fill={color}
          />
          <circle cx="23.5" cy="9.2" r="2.4" fill={color} />
        </svg>
      );

    case "qwen":
      // Alibaba Qwen faceted geometric star
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <polygon
            points="16,3 20.2,11.8 29,16 20.2,20.2 16,29 11.8,20.2 3,16 11.8,11.8"
            stroke={color}
            strokeWidth="2.2"
            fill={color}
            fillOpacity="0.22"
          />
          <polygon points="16,8.2 23.8,16 16,23.8 8.2,16" fill={color} />
        </svg>
      );

    case "human":
      // Human player crown mark
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <path
            d="M4.5 23.5L7 10.5L12.5 15.5L16 8L19.5 15.5L25 10.5L27.5 23.5H4.5Z"
            fill={color}
          />
          <rect x="6" y="25" width="20" height="2.4" rx="1.2" fill={color} />
        </svg>
      );

    default:
      // Built-in heuristic strategy chip mark
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 32 32"
          fill="none"
          className={className}
          aria-hidden="true"
        >
          <rect x="8.5" y="8.5" width="15" height="15" rx="3" stroke={color} strokeWidth="2.3" />
          <rect x="13" y="13" width="6" height="6" rx="1" fill={color} />
          <path
            d="M12.5 4V8.5M19.5 4V8.5M12.5 23.5V28M19.5 23.5V28M4 12.5H8.5M4 19.5H8.5M23.5 12.5H28M23.5 19.5H28"
            stroke={color}
            strokeWidth="2.1"
            strokeLinecap="round"
          />
        </svg>
      );
  }
};
