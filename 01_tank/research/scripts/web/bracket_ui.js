/**
 * NBA Playoff-Style Visual Tournament Bracket & Championship Finale Renderer
 * Pure ES Module generating rich semantic HTML/SVG for F1–F6 tournament states
 * in three modes: 'preview' (before starting), 'live' (in progress), 'completed' (finale podium).
 */

import {
  formatModelLabel,
  getF4CrossGenSummary,
  getIronmanStandings,
  getOverallStandings,
} from './tournament.js';

function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function getBrandColor(modelKeyOrName) {
  const s = String(modelKeyOrName || '').toLowerCase();
  if (s.includes('gemini')) return '#9333ea';
  if (s.includes('claude')) return '#f97316';
  if (s.includes('gpt')) return '#10b981';
  if (s.includes('ds_') || s.includes('deepseek')) return '#2563eb';
  if (s.includes('glm')) return '#06b6d4';
  if (s.includes('kimi')) return '#ec4899';
  if (s.includes('qwen')) return '#eab308';
  if (s.includes('minimax')) return '#ef4444';
  if (s.includes('doubao_seed_evolving')) return '#8b5cf6';
  if (s.includes('doubao_seed_2_1_turbo')) return '#0ea5e9';
  if (s.includes('doubao_seed_2_1_lite')) return '#14b8a6';
  if (s.includes('doubao')) return '#6366f1';
  return '#64748b';
}

function getStageStatusMeta(stage, stageIdx, state, isPreview) {
  if (isPreview) {
    return { label: `${stage.matches} 轮`, cls: 'preview' };
  }
  if (stage.status === 'completed') {
    return { label: `✓ 完赛 ${stage.matchRecords.length}/${stage.matches}轮`, cls: 'completed' };
  }
  if (stageIdx === state.currentStageIndex && state.status !== 'completed') {
    return { label: `● 激战 ${stage.matchRecords.length}/${stage.matches}轮`, cls: 'active' };
  }
  return { label: `待开赛 · ${stage.matches} 轮`, cls: 'pending' };
}

function buildPendingSlotLabels(stage, state) {
  const refs = stage.modelsFromStages || [];
  if (refs.length === 0) return ['待定席位'];
  const stageMap = new Map(state.stages.map((s) => [s.stageId, s]));
  const labels = [];
  for (const ref of refs) {
    if (ref.startsWith('top_winners:')) {
      const parts = ref.split(':');
      const count = parseInt(parts[2], 10) || 3;
      for (let k = 1; k <= count; k++) {
        labels.push(`四组头名直通席位 #${k}`);
      }
    } else if (ref.startsWith('runnerup:')) {
      const ids = (ref.split(':')[1] || '').split(',').filter(Boolean);
      for (const id of ids) {
        const src = stageMap.get(id);
        labels.push(`${src ? src.shortTitle : id} 第2名`);
      }
    } else if (ref.includes(':')) {
      const [id, rkStr] = ref.split(':');
      const src = stageMap.get(id);
      const srcName = src ? src.shortTitle : id;
      const rk = parseInt(rkStr, 10) || 1;
      labels.push(rk === 1 ? `${srcName} 冠军` : `${srcName} 第${rk}名`);
    } else {
      labels.push(ref);
    }
  }
  const extras = Array.isArray(stage.extraModels) ? stage.extraModels : [];
  for (const ex of extras) {
    const key = typeof ex === 'string' ? ex : ex?.modelKey || ex?.id || '';
    if (key) labels.push(`守关 · ${formatModelLabel(key)}`);
  }
  return labels;
}

/**
 * Render a single NBA-style series/group card inside the bracket.
 */
function renderStageCard(stage, state, opts = {}) {
  if (!stage) return '';
  const {
    isPreview = false,
    isFinals = false,
    isWildcard = false,
    isThirdPlace = false,
    showTeam = false,
    compact = false,
  } = opts;
  const stageIdx = state.stages.indexOf(stage);
  const stMeta = getStageStatusMeta(stage, stageIdx, state, isPreview);
  const isDone = !isPreview && stage.status === 'completed';
  const isActive = !isPreview && stageIdx === state.currentStageIndex && state.status !== 'completed';
  const advTop = Math.max(0, stage.advanceTop || (isFinals ? 1 : 0));

  const cardClasses = [
    'bk-card',
    isFinals ? 'bk-card-finals' : '',
    isWildcard ? 'bk-card-wildcard' : '',
    isThirdPlace ? 'bk-card-third' : '',
    isActive ? 'is-active' : '',
    isDone ? 'is-done' : '',
    compact ? 'is-compact' : '',
  ]
    .filter(Boolean)
    .join(' ');

  let rowsHtml = '';
  const standings = stage.standings && stage.standings.length > 0 ? stage.standings : null;
  const entrants = stage.entrants && stage.entrants.length > 0 ? stage.entrants : null;

  if (standings && standings.length > 0) {
    rowsHtml = standings
      .map((r, i) => {
        const rank = r.rank || i + 1;
        const color = getBrandColor(r.modelKey || r.label);
        const isChamp = isFinals && isDone && rank === 1;
        const isThirdWin = isThirdPlace && isDone && rank === 1;
        const isAdv = !isFinals && !isThirdPlace && isDone && advTop > 0 && rank <= advTop;
        const isElim = isDone && !isChamp && !isThirdWin && !isAdv;
        const rowCls = [
          'bk-row',
          isChamp ? 'is-champion' : '',
          isThirdWin ? 'is-third-winner' : '',
          isAdv ? 'is-advancing' : '',
          isElim ? 'is-eliminated' : '',
        ]
          .filter(Boolean)
          .join(' ');

        const rankIcon = isChamp
          ? '🏆'
          : isThirdWin
            ? '🥉'
            : isFinals && isDone && rank === 2
              ? '🥈'
              : isFinals && isDone && rank === 3
                ? '🥉'
                : `${rank}`;

        const teamTag =
          showTeam && r.team
            ? `<span class="bk-team-tag ${r.team === 'V1' ? 'v1' : 'v2'}">${esc(r.team)}</span>`
            : '';
        const advBadge = isChamp
          ? '<span class="bk-badge-champ">总冠军</span>'
          : isThirdWin
            ? '<span class="bk-badge-third">季军</span>'
            : isAdv
              ? '<span class="bk-badge-adv">晋级</span>'
              : '';

        const isSingleRoundStage = stage.matches === 1;
        const seriesScoring = state.config.scoring || 'cumulative';
        let scoreCols;
        if (isPreview) {
          scoreCols = `<span class="bk-pts muted">—</span>`;
        } else if (isSingleRoundStage) {
          scoreCols = `<strong class="bk-pts" title="本轮真实得分">${r.roundWins}分</strong>`;
        } else if (seriesScoring === 'win_count') {
          scoreCols = `<span class="bk-sub" title="累计得分">${r.roundWins}分</span><strong class="bk-pts">${r.matchWins}胜</strong>`;
        } else if (seriesScoring === 'cumulative') {
          scoreCols = `<span class="bk-sub" title="胜轮数">${r.matchWins}胜</span><strong class="bk-pts">${r.points}分</strong>`;
        } else {
          scoreCols = `<span class="bk-sub" title="胜轮/累计局分">${r.matchWins}胜·${r.roundWins}分</span><strong class="bk-pts">${r.points}</strong>`;
        }

        return `
          <div class="${rowCls}" style="--brand:${color}">
            <span class="bk-color-bar"></span>
            <span class="bk-rank">${rankIcon}</span>
            ${teamTag}
            <span class="bk-name" title="${esc(r.label)}">${esc(r.label)}</span>
            ${advBadge}
            <div class="bk-metrics">${scoreCols}</div>
          </div>
        `;
      })
      .join('');
  } else if (entrants && entrants.length > 0) {
    rowsHtml = entrants
      .map((e, i) => {
        const color = getBrandColor(e.modelKey || e.label);
        return `
          <div class="bk-row" style="--brand:${color}">
            <span class="bk-color-bar"></span>
            <span class="bk-rank">${i + 1}</span>
            <span class="bk-name">${esc(e.label)}</span>
            <div class="bk-metrics"><span class="bk-pts muted">—</span></div>
          </div>
        `;
      })
      .join('');
  } else {
    const placeholders = buildPendingSlotLabels(stage, state);
    rowsHtml = placeholders
      .map(
        (lbl, i) => `
        <div class="bk-row is-placeholder">
          <span class="bk-color-bar"></span>
          <span class="bk-rank">${i + 1}</span>
          <span class="bk-name muted">${esc(lbl)}</span>
          <div class="bk-metrics"><span class="bk-pts muted">待定</span></div>
        </div>
      `
      )
      .join('');
  }

  // Per-round mini pills (R1, R2, ...) if rounds have been played
  let matchStripHtml = '';
  if (!isPreview && stage.matchRecords && stage.matchRecords.length > 0) {
    matchStripHtml = `
      <div class="bk-match-strip">
        ${stage.matchRecords
          .map((rec, idx) => {
            const win = rec.players?.find((p) => p.key === rec.winnerKey);
            const winLbl = win ? win.label : '平局';
            const scores = (rec.players || []).map((p) => p.score).join(':');
            return `<span class="bk-match-dot ${rec.isSuddenDeath ? 'sd' : ''}" title="第 ${idx + 1} 轮 (Seed ${rec.seed}) · ${esc(winLbl)} 胜 (${scores})">第${idx + 1}轮 ${esc(winLbl.split(' ').slice(-1)[0])}</span>`;
          })
          .join('')}
      </div>
    `;
  }

  const rsIcon = stage.ruleset === 'powerup' ? '⚡' : '⚔️';
  const tv = stage.targetValue || stage.firstTo || 5;
  const endTxt = stage.endMode === 'fixed_rounds' ? `每轮${tv}局(平加赛)` : `抢${tv}分`;
  const scTxt = stage.roundScoring === 'combat' ? '战斗分' : '存活分';
  const subInfo = `${rsIcon} ${endTxt} · ${scTxt}${stage.suddenDeathAdded ? ' · ⚡加赛轮' : ''}`;

  return `
    <div class="${cardClasses}" data-bk-stage-idx="${stageIdx}">
      <div class="bk-card-head">
        <span class="bk-card-title">${esc(stage.title)}</span>
        <span class="bk-status ${stMeta.cls}">${esc(stMeta.label)}</span>
      </div>
      <div class="bk-card-sub">${esc(subInfo)}</div>
      <div class="bk-rows">${rowsHtml}</div>
      ${matchStripHtml}
    </div>
  `;
}

/**
 * SVG Playoff Connector Fork (Left Conference -> Center or Mirrored Right Conference -> Center)
 */
function renderPlayoffConnector(side, topDone, bottomDone) {
  const isLeft = side === 'left';
  const topCls = topDone ? 'bk-conn-path lit' : 'bk-conn-path';
  const botCls = bottomDone ? 'bk-conn-path lit' : 'bk-conn-path';
  const midCls = topDone || bottomDone ? 'bk-conn-path lit' : 'bk-conn-path';
  if (isLeft) {
    return `
      <div class="bk-connector" aria-hidden="true">
        <svg viewBox="0 0 56 260" preserveAspectRatio="none">
          <path class="${topCls}" d="M 0 62 H 28 V 130" />
          <path class="${botCls}" d="M 0 198 H 28 V 130" />
          <path class="${midCls}" d="M 28 130 H 56" />
        </svg>
      </div>
    `;
  }
  return `
    <div class="bk-connector" aria-hidden="true">
      <svg viewBox="0 0 56 260" preserveAspectRatio="none">
        <path class="${topCls}" d="M 56 62 H 28 V 130" />
        <path class="${botCls}" d="M 56 198 H 28 V 130" />
        <path class="${midCls}" d="M 28 130 H 0" />
      </svg>
    </div>
  `;
}

function renderSingleArrowConnector(side, isLit) {
  const cls = isLit ? 'bk-conn-path lit' : 'bk-conn-path';
  if (side === 'left') {
    return `
      <div class="bk-connector bk-connector-single" aria-hidden="true">
        <svg viewBox="0 0 48 120" preserveAspectRatio="none">
          <path class="${cls}" d="M 0 60 H 48" />
        </svg>
      </div>
    `;
  }
  return `
    <div class="bk-connector bk-connector-single" aria-hidden="true">
      <svg viewBox="0 0 48 120" preserveAspectRatio="none">
        <path class="${cls}" d="M 48 60 H 0" />
      </svg>
    </div>
  `;
}

/**
 * Aggregate tournament-wide awards (Kill King, PowerUp Weapon King, Safest Survivor, Speed Demon)
 */
function computeTournamentAwards(state) {
  const byModel = new Map();
  let totalMatches = 0;
  let totalRounds = 0;

  for (const st of state.stages || []) {
    for (const rec of st.matchRecords || []) {
      totalMatches += 1;
      totalRounds += Number(rec.roundsPlayed) || 0;
      for (const p of rec.players || []) {
        const key = p.modelKey || p.key;
        if (!byModel.has(key)) {
          byModel.set(key, {
            key,
            label: formatModelLabel(key),
            matches: 0,
            kills: 0,
            weaponKills: 0,
            deaths: 0,
            suicides: 0,
            calls: 0,
            totalMs: 0,
          });
        }
        const a = byModel.get(key);
        a.matches += 1;
        a.kills += Number(p.kills) || 0;
        a.weaponKills += Number(p.weaponKills) || 0;
        a.deaths += Number(p.deaths) || 0;
        a.suicides += Number(p.suicides) || 0;
        const c = Number(p.calls) || 0;
        a.calls += c;
        a.totalMs += (Number(p.avgTimeMs) || 0) * c;
      }
    }
  }

  const list = Array.from(byModel.values());
  if (list.length === 0) return { totalMatches, totalRounds, awards: [] };

  const awards = [];
  const killKing = list.slice().sort((a, b) => b.kills - a.kills)[0];
  if (killKing && killKing.kills > 0) {
    awards.push({ icon: '🎯', title: '全场击杀王', label: killKing.label, val: `${killKing.kills} 杀` });
  }
  const wpnKing = list.slice().sort((a, b) => b.weaponKills - a.weaponKills)[0];
  if (wpnKing && wpnKing.weaponKills > 0) {
    awards.push({ icon: '⚡', title: '道具杀王', label: wpnKing.label, val: `${wpnKing.weaponKills} 技杀` });
  }
  const eligibleSafe = list.filter((x) => x.deaths >= 4);
  if (eligibleSafe.length > 0) {
    const safest = eligibleSafe
      .slice()
      .sort((a, b) => a.suicides / a.deaths - b.suicides / b.deaths || b.kills - a.kills)[0];
    const rate = ((safest.suicides / safest.deaths) * 100).toFixed(1);
    awards.push({ icon: '🛡️', title: '最稳生存王', label: safest.label, val: `${rate}% 自杀率` });
  }
  const eligibleFast = list.filter((x) => x.calls > 0);
  if (eligibleFast.length > 0) {
    const fastest = eligibleFast.slice().sort((a, b) => a.totalMs / a.calls - b.totalMs / b.calls)[0];
    const ms = (fastest.totalMs / fastest.calls).toFixed(2);
    awards.push({ icon: '🚀', title: '极速算力王', label: fastest.label, val: `${ms} ms/帧` });
  }

  return { totalMatches, totalRounds, awards };
}

/**
 * Championship Finale Podium Banner (shown prominently when tournament completes!)
 */
function renderChampionshipHero(state, isPreview) {
  const isCompleted = !isPreview && state.status === 'completed';
  if (!isCompleted) return '';

  const fmt = state.config.formatId;
  const { totalMatches, totalRounds, awards } = computeTournamentAwards(state);

  let championLabel = '-';
  let championColor = '#f59e0b';
  let championSub = '';
  let podiumHtml = '';

  if (fmt === 'F4_cross_gen_clash') {
    const f4 = getF4CrossGenSummary(state);
    if (f4) {
      const v1Win = f4.leader === 'V1';
      const v2Win = f4.leader === 'V2';
      championLabel = v1Win ? '⚔️ V1 纯枪法阵营' : v2Win ? '⚡ V2 道具阵营' : '🤝 跨代平分秋色';
      championColor = v1Win ? '#60a5fa' : v2Win ? '#f59e0b' : '#94a3b8';
      championSub = `阵营总分 ${f4.v1.points} : ${f4.v2.points} · 个人 MVP：${f4.mvp ? `${f4.mvp.label} (${f4.mvp.points}分)` : '-'}`;
      podiumHtml = `
        <div class="bk-podium-chips">
          <div class="bk-podium-chip ${v1Win ? 'gold' : ''}">⚔️ V1 阵营 <strong>${f4.v1.points}分</strong> (${f4.v1.roundWins}W / ${f4.v1.kills}杀)</div>
          <div class="bk-podium-chip ${v2Win ? 'gold' : ''}">⚡ V2 阵营 <strong>${f4.v2.points}分</strong> (${f4.v2.roundWins}W / ${f4.v2.kills}杀)</div>
        </div>
      `;
    }
  } else if (state.koth) {
    const k = state.koth;
    championLabel = formatModelLabel(k.currentKing);
    championColor = getBrandColor(k.currentKing);
    championSub = `最终守擂称王 · 最高连胜 ${k.maxStreak} 轮 (${formatModelLabel(k.maxStreakHolder)}) · 共打满 ${totalMatches} 局`;
    podiumHtml = `
      <div class="bk-podium-chips">
        <div class="bk-podium-chip gold">👑 最终擂主：<strong>${esc(championLabel)}</strong> (${k.currentStreak}连胜)</div>
        <div class="bk-podium-chip">🛡️ 初始擂主：${esc(formatModelLabel(k.initialDefender))} (${k.initialDefenderStreak}连胜)</div>
        ${k.dethronedBy ? `<div class="bk-podium-chip">⚔️ 终结者：${esc(formatModelLabel(k.dethronedBy))}</div>` : '<div class="bk-podium-chip">✨ 全程不败卫冕！</div>'}
      </div>
    `;
  } else {
    const finalStandings = getOverallStandings(state, state.stages.length - 1);
    const first = finalStandings[0];
    const second = finalStandings[1];
    let third = finalStandings[2];

    // For F3-A 1v1 Cup, pull 3rd place from third_place stage!
    if (fmt === 'F3_1v1_duels') {
      const thirdStage = state.stages.find((s) => s.stageId === 'third_place');
      if (thirdStage && thirdStage.standings?.[0]) {
        third = thirdStage.standings[0];
      }
    }

    if (first) {
      championLabel = first.label;
      championColor = getBrandColor(first.modelKey || first.label);
      const unit = state.config.scoring === 'win_count' ? '胜' : '分';
      championSub = `最终成绩 ${first.points}${unit} · ${first.matchWins} 轮胜出 · 累计 ${first.roundWins} 分 · ${first.kills} 击杀 · 共 ${totalMatches} 轮 ${totalRounds} 局`;
    }
    const u = state.config.scoring === 'win_count' ? '胜' : '分';
    podiumHtml = `
      <div class="bk-podium-chips">
        ${first ? `<div class="bk-podium-chip gold">🥇 冠军 <strong>${esc(first.label)}</strong> (${first.points}${u})</div>` : ''}
        ${second ? `<div class="bk-podium-chip silver">🥈 亚军 <strong>${esc(second.label)}</strong> (${second.points}${u})</div>` : ''}
        ${third ? `<div class="bk-podium-chip bronze">🥉 季军 <strong>${esc(third.label)}</strong> (${third.points}${u})</div>` : ''}
      </div>
    `;
  }

  const awardsHtml =
    awards.length > 0
      ? `
        <div class="bk-awards-strip">
          ${awards
            .map(
              (a) => `
            <div class="bk-award-pill">
              <span class="bk-award-icon">${a.icon}</span>
              <span class="bk-award-title">${esc(a.title)}</span>
              <strong>${esc(a.label)}</strong>
              <span class="bk-award-val">${esc(a.val)}</span>
            </div>
          `
            )
            .join('')}
        </div>
      `
      : '';

  return `
    <div class="bk-champion-hero" style="--champ-color:${championColor}">
      <div class="bk-champ-main">
        <div class="bk-trophy-glow">🏆</div>
        <div class="bk-champ-info">
          <div class="bk-champ-eyebrow">TOURNAMENT CHAMPION · ${esc(state.config.name)}</div>
          <div class="bk-champ-name">${esc(championLabel)}</div>
          <div class="bk-champ-sub">${esc(championSub)}</div>
        </div>
      </div>
      ${podiumHtml}
      ${awardsHtml}
    </div>
  `;
}

/* ==================== Format-Specific NBA Bracket Layouts ==================== */

function renderSymmetrical4GroupBracket(state, isPreview, confLabels) {
  const byId = new Map(state.stages.map((s) => [s.stageId, s]));
  const g1 = byId.get(confLabels.leftTopId);
  const g2 = byId.get(confLabels.leftBotId);
  const g3 = byId.get(confLabels.rightTopId);
  const g4 = byId.get(confLabels.rightBotId);
  const wildcard = byId.get('wildcard_playin');
  const finals = byId.get('grand_final');

  const ltDone = !isPreview && g1?.status === 'completed';
  const lbDone = !isPreview && g2?.status === 'completed';
  const rtDone = !isPreview && g3?.status === 'completed';
  const rbDone = !isPreview && g4?.status === 'completed';
  const wcDone = !isPreview && wildcard?.status === 'completed';

  const wildcardBlock = wildcard
    ? `
      <div class="bk-wildcard-link ${wcDone ? 'lit' : ''}">▲ 败者组胜者晋级总决赛 ▲</div>
      ${renderStageCard(wildcard, state, { isPreview, isWildcard: true, compact: true })}
    `
    : '';

  return `
    <div class="bk-nba-grid">
      <div class="bk-col bk-col-wing">
        <div class="bk-conf-label left">${esc(confLabels.leftTitle)}</div>
        ${renderStageCard(g1, state, { isPreview })}
        ${renderStageCard(g2, state, { isPreview })}
      </div>

      ${renderPlayoffConnector('left', ltDone, lbDone)}

      <div class="bk-col bk-col-center">
        <div class="bk-conf-label center">🏆 GRAND FINALS · 巅峰总决赛</div>
        ${renderStageCard(finals, state, { isPreview, isFinals: true })}
        ${wildcardBlock}
      </div>

      ${renderPlayoffConnector('right', rtDone, rbDone)}

      <div class="bk-col bk-col-wing">
        <div class="bk-conf-label right">${esc(confLabels.rightTitle)}</div>
        ${renderStageCard(g3, state, { isPreview })}
        ${renderStageCard(g4, state, { isPreview })}
      </div>
    </div>
  `;
}

function renderF3CupBracket(state, isPreview) {
  const byId = new Map(state.stages.map((s) => [s.stageId, s]));
  const semi1 = byId.get('semi_1');
  const semi2 = byId.get('semi_2');
  const third = byId.get('third_place');
  const finals = byId.get('grand_final');

  const s1Done = !isPreview && semi1?.status === 'completed';
  const s2Done = !isPreview && semi2?.status === 'completed';

  return `
    <div class="bk-nba-grid bk-nba-1v1">
      <div class="bk-col bk-col-wing bk-col-single">
        <div class="bk-conf-label left">上半区 · 半决赛 ①</div>
        ${renderStageCard(semi1, state, { isPreview })}
      </div>

      ${renderSingleArrowConnector('left', s1Done)}

      <div class="bk-col bk-col-center">
        <div class="bk-conf-label center">🏆 1v1 冠军总决赛</div>
        ${renderStageCard(finals, state, { isPreview, isFinals: true })}
        <div class="bk-third-divider">半决赛败者争夺季军</div>
        ${renderStageCard(third, state, { isPreview, isThirdPlace: true, compact: true })}
      </div>

      ${renderSingleArrowConnector('right', s2Done)}

      <div class="bk-col bk-col-wing bk-col-single">
        <div class="bk-conf-label right">下半区 · 半决赛 ②</div>
        ${renderStageCard(semi2, state, { isPreview })}
      </div>
    </div>
  `;
}

function renderF3KothGauntlet(state, isPreview) {
  const k = state.koth;
  const initDef = k?.initialDefender || state.stages[0]?.entrants?.[0]?.modelKey || '';
  const curKing = k?.currentKing || initDef;

  const boutsHtml = state.stages
    .map((st, idx) => {
      const done = !isPreview && st.status === 'completed';
      const active = !isPreview && idx === state.currentStageIndex && state.status !== 'completed';
      const boutRec = k?.bouts?.find((b) => b.boutIndex === idx);
      let badge = '';
      if (done && boutRec) {
        badge = boutRec.dethroned
          ? '<span class="bk-koth-badge dethrone">⚔️ 攻擂登基</span>'
          : '<span class="bk-koth-badge defend">🛡️ 守擂成功</span>';
      }
      return `
        <div class="bk-gauntlet-step">
          <div class="bk-gauntlet-arrow ${done ? 'lit' : active ? 'active' : ''}">➔</div>
          <div class="bk-gauntlet-node">
            ${badge}
            ${renderStageCard(st, state, { isPreview, compact: true })}
          </div>
        </div>
      `;
    })
    .join('');

  return `
    <div class="bk-gauntlet-wrap">
      <div class="bk-throne-card" style="--brand:${getBrandColor(initDef)}">
        <div class="bk-throne-eyebrow">👑 初始擂主</div>
        <div class="bk-throne-name">${esc(formatModelLabel(initDef))}</div>
        <div class="bk-throne-meta">一穿 ${state.stages.length} 挑战赛</div>
      </div>
      <div class="bk-gauntlet-track">${boutsHtml}</div>
      <div class="bk-throne-card final ${!isPreview && state.status === 'completed' ? 'lit' : ''}" style="--brand:${getBrandColor(curKing)}">
        <div class="bk-throne-eyebrow">🏆 ${!isPreview && state.status === 'completed' ? '最终擂主' : '当前擂主'}</div>
        <div class="bk-throne-name">${esc(formatModelLabel(curKing))}</div>
        <div class="bk-throne-meta">${isPreview ? '等待开擂' : `当前连胜 ${k?.currentStreak || 0} 轮`}</div>
      </div>
    </div>
  `;
}

function renderF4CrossGenBracket(state, isPreview) {
  const stage = state.stages[0];
  const f4 = getF4CrossGenSummary(state);
  const standings = stage?.standings || [];
  const v1Rows = standings.filter((r) => r.team === 'V1');
  const v2Rows = standings.filter((r) => r.team === 'V2');

  const renderFactionWing = (title, teamCls, rows, summary) => `
    <div class="bk-faction-card ${teamCls} ${!isPreview && f4?.leader === (teamCls === 'v1' ? 'V1' : 'V2') ? 'is-leading' : ''}">
      <div class="bk-faction-head">
        <span>${title}</span>
        <strong class="bk-faction-total">${isPreview ? '—' : `${summary?.points ?? 0} 分`}</strong>
      </div>
      <div class="bk-faction-sub">${isPreview ? '2 名车手联合作战' : `${summary?.matchWins ?? 0} 吃鸡 · ${summary?.roundWins ?? 0} 胜回合 · ${summary?.kills ?? 0} 击杀`}</div>
      <div class="bk-rows">
        ${rows
          .map(
            (r, i) => `
          <div class="bk-row" style="--brand:${getBrandColor(r.modelKey)}">
            <span class="bk-color-bar"></span>
            <span class="bk-rank">${i + 1}</span>
            <span class="bk-team-tag ${teamCls}">${teamCls.toUpperCase()}</span>
            <span class="bk-name">${esc(r.label)}</span>
            <div class="bk-metrics">
              ${isPreview ? '<span class="bk-pts muted">—</span>' : `<span class="bk-sub">${r.roundWins}W · ${r.kills}杀</span><strong class="bk-pts">${r.points}</strong>`}
            </div>
          </div>
        `
          )
          .join('')}
      </div>
    </div>
  `;

  const matchCards = Array.from({ length: stage?.matches || 4 }, (_, idx) => {
    const rec = stage?.matchRecords?.[idx];
    if (!rec) {
      return `
        <div class="bk-series-slot pending">
          <span class="bk-slot-g">G${idx + 1}</span>
          <span class="bk-slot-txt">待开赛 · 座次+${idx}</span>
        </div>
      `;
    }
    const win = rec.players.find((p) => p.key === rec.winnerKey);
    const teamTag = win?.team ? `<span class="bk-team-tag ${win.team === 'V1' ? 'v1' : 'v2'}">${win.team}</span>` : '';
    const scores = rec.players.map((p) => p.score).join(':');
    return `
      <div class="bk-series-slot done">
        <span class="bk-slot-g">G${idx + 1}</span>
        ${teamTag}
        <strong class="bk-slot-win">${esc(win ? win.label : '平局')}</strong>
        <span class="bk-slot-score">${scores}</span>
      </div>
    `;
  }).join('');

  return `
    <div class="bk-f4-grid">
      ${renderFactionWing('⚔️ Classic V1 纯枪法阵营', 'v1', v1Rows, f4?.v1)}
      <div class="bk-f4-center">
        <div class="bk-vs-badge">VS</div>
        <div class="bk-f4-subtitle">道具模式 4 局座次全轮换</div>
        <div class="bk-series-slots">${matchCards}</div>
      </div>
      ${renderFactionWing('⚡ PowerUp V2 道具阵营', 'v2', v2Rows, f4?.v2)}
    </div>
  `;
}

function renderF5IronmanBracket(state, isPreview) {
  const half1 = state.stages[0];
  const half2 = state.stages[1];
  const overall = getIronmanStandings(state);
  const h1Done = !isPreview && half1?.status === 'completed';
  const h2Done = !isPreview && half2?.status === 'completed';

  const totalRowsHtml = overall
    .map((r, i) => {
      const rank = r.rank || i + 1;
      const isChamp = !isPreview && state.status === 'completed' && rank === 1;
      const icon = isChamp ? '🏆' : rank === 2 && h2Done ? '🥈' : rank === 3 && h2Done ? '🥉' : String(rank);
      return `
        <div class="bk-row ${isChamp ? 'is-champion' : ''}" style="--brand:${getBrandColor(r.modelKey)}">
          <span class="bk-color-bar"></span>
          <span class="bk-rank">${icon}</span>
          <span class="bk-name">${esc(r.label)}</span>
          <div class="bk-metrics">
            ${
              isPreview
                ? '<span class="bk-pts muted">—</span>'
                : `<span class="bk-sub">⚔️${r.classicPoints ?? 0} + ⚡${r.powerupPoints ?? 0}</span><strong class="bk-pts">${r.points}</strong>`
            }
          </div>
        </div>
      `;
    })
    .join('');

  return `
    <div class="bk-f5-grid">
      <div class="bk-col">
        <div class="bk-conf-label left">上半场 · Classic V1</div>
        ${renderStageCard(half1, state, { isPreview })}
      </div>
      <div class="bk-flow-arrow ${h1Done ? 'lit' : ''}">
        <span>中场切 V2</span>
        <strong>➔</strong>
      </div>
      <div class="bk-col">
        <div class="bk-conf-label center">下半场 · PowerUp V2</div>
        ${renderStageCard(half2, state, { isPreview })}
      </div>
      <div class="bk-flow-arrow ${h2Done ? 'lit' : ''}">
        <span>合计总分</span>
        <strong>➔</strong>
      </div>
      <div class="bk-col">
        <div class="bk-conf-label right">🏆 全能铁人总榜</div>
        <div class="bk-card bk-card-finals ${h2Done ? 'is-done' : ''}">
          <div class="bk-card-head">
            <span class="bk-card-title">🏆 双模综合积分榜</span>
            <span class="bk-status ${h2Done ? 'completed' : isPreview ? 'preview' : 'active'}">${h2Done ? '✓ 最终榜' : isPreview ? '经典+道具' : '实时累计'}</span>
          </div>
          <div class="bk-card-sub">经典 V1 积分 + 道具 V2 积分 = 总分</div>
          <div class="bk-rows">${totalRowsHtml}</div>
        </div>
      </div>
    </div>
  `;
}

function renderF6CustomSeriesBracket(state, isPreview) {
  const stage = state.stages[0];
  const matchSlots = Array.from({ length: stage?.matches || 1 }, (_, idx) => {
    const rec = stage?.matchRecords?.[idx];
    if (!rec) {
      return `
        <div class="bk-f6-match pending">
          <div class="bk-f6-mhead"><strong>第 ${idx + 1} 局</strong><span>待开赛 · 座次+${state.config.rotateSeats ? idx : 0}</span></div>
          <div class="bk-f6-mbody muted">等待轮换开战</div>
        </div>
      `;
    }
    const win = rec.players.find((p) => p.key === rec.winnerKey);
    const pills = rec.players
      .map(
        (p) =>
          `<span class="bk-mini-pill ${p.key === rec.winnerKey ? 'win' : ''}" style="--brand:${getBrandColor(p.modelKey)}">${esc(p.label)} <b>${p.score}</b></span>`
      )
      .join('');
    return `
      <div class="bk-f6-match done">
        <div class="bk-f6-mhead"><strong>第 ${idx + 1} 局</strong><span>Seed ${rec.seed} · ${rec.cell}px · 🏆 ${esc(win ? win.label : '平局')}</span></div>
        <div class="bk-f6-mbody">${pills}</div>
      </div>
    `;
  }).join('');

  return `
    <div class="bk-f6-grid">
      <div class="bk-col">
        <div class="bk-conf-label left">逐局战绩进度 (${stage?.matchRecords?.length || 0}/${stage?.matches || 0} 局)</div>
        <div class="bk-f6-matches">${matchSlots}</div>
      </div>
      <div class="bk-col">
        <div class="bk-conf-label right">🏆 系列赛总积分榜</div>
        ${renderStageCard(stage, state, { isPreview, isFinals: true })}
      </div>
    </div>
  `;
}

function renderF8GauntletBracket(state, isPreview) {
  const s1 = state.stages[0];
  const s2 = state.stages[1];
  const s3 = state.stages[2];
  return `
    <div class="bk-f5-grid">
      <div class="bk-col">
        <div class="bk-conf-label left">第 1 关 · 豆包内战选拔 (前 2 出线)</div>
        ${renderStageCard(s1, state, { isPreview })}
      </div>
      <div class="bk-arrow-col">
        <div class="bk-arrow-badge">前 2 名<br/>进军国产战 →</div>
      </div>
      <div class="bk-col">
        <div class="bk-conf-label">第 2 关 · 国产阵营突围 (前 2 出线)</div>
        ${renderStageCard(s2, state, { isPreview })}
      </div>
      <div class="bk-arrow-col">
        <div class="bk-arrow-badge">前 2 名<br/>迎战巅峰 →</div>
      </div>
      <div class="bk-col">
        <div class="bk-conf-label right">第 3 关 · 巅峰外战总决赛</div>
        ${renderStageCard(s3, state, { isPreview, isFinals: true })}
      </div>
    </div>
  `;
}

/**
 * Main entry point: render the entire NBA-style Playoff Bracket & Championship Finale body.
 */
export function renderBracketBoardHtml(state, { isPreview = false } = {}) {
  if (!state || !state.config) {
    return '<div class="empty-hint">暂无赛制数据，请先在右侧「🏟️ 赛制中心」选择一套赛制。</div>';
  }

  const fmt = state.config.formatId;
  const heroHtml = renderChampionshipHero(state, isPreview);

  let diagramHtml = '';
  if (fmt === 'F1_tier_championship') {
    diagramHtml = renderSymmetrical4GroupBracket(state, isPreview, {
      leftTitle: '上半区 · 顶级 & 旗舰组',
      rightTitle: '下半区 · 普通 & 国产组',
      leftTopId: 'group_top',
      leftBotId: 'group_flagship',
      rightTopId: 'group_standard',
      rightBotId: 'group_china',
    });
  } else if (fmt === 'F2_faction_masters') {
    const isDoubaoGrp = state.config.f2ChinaVariant === 'doubao_family';
    diagramHtml = renderSymmetrical4GroupBracket(state, isPreview, {
      leftTitle: '左半区 · GPT & Gemini 家族',
      rightTitle: isDoubaoGrp ? '右半区 · Claude & 豆包家族' : '右半区 · Claude & 国产阵营',
      leftTopId: 'group_gpt',
      leftBotId: 'group_gemini',
      rightTopId: 'group_claude',
      rightBotId: 'group_china',
    });
  } else if (fmt === 'F3_1v1_duels') {
    diagramHtml =
      state.config.subMode === 'koth'
        ? renderF3KothGauntlet(state, isPreview)
        : renderF3CupBracket(state, isPreview);
  } else if (fmt === 'F4_cross_gen_clash') {
    diagramHtml = renderF4CrossGenBracket(state, isPreview);
  } else if (fmt === 'F5_dual_mode_ironman') {
    diagramHtml = renderF5IronmanBracket(state, isPreview);
  } else if (fmt === 'F7_doubao_civil_war') {
    if (state.config.f7SubMode === 'cup') {
      diagramHtml = renderF3CupBracket(state, isPreview);
    } else if (state.config.f7SubMode === 'ironman') {
      diagramHtml = renderF5IronmanBracket(state, isPreview);
    } else {
      diagramHtml = renderF6CustomSeriesBracket(state, isPreview);
    }
  } else if (fmt === 'F8_doubao_gauntlet') {
    diagramHtml = renderF8GauntletBracket(state, isPreview);
  } else {
    diagramHtml = renderF6CustomSeriesBracket(state, isPreview);
  }

  return `
    ${heroHtml}
    <div class="bk-canvas-section">
      ${diagramHtml}
    </div>
  `;
}
