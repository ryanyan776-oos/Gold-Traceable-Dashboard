(() => {
  'use strict';

  const STORAGE_KEY = 'gold-dashboard-csv-v2';

  const FALLBACK_SAMPLE = [
    { date: '2026-09-01', spot: 792.4, spot_contract: 'au2612', shfe_iv: 24.8, sge_iv: 24.2, sge_1w: 23.1, sge_3m: 24.6, sge_6m: 24.9, sge_1y: 25.1, sge_1m_rr25: 0.45, sge_1m_bf25: 0.62, hv20: 19.4, iv_percentile: 45.0, iv_rank: 42.0, cross_spread: -0.6, term_slope: 2.0, term_regime: 'Contango', signal: 'Neutral', signal_strength: '低', signal_reason: '示例快照：波动率处于中性区间。', data_source: 'Local Sample', quality_status: '正常', anomaly_flags: '', missing_fields: '' },
    { date: '2026-10-15', spot: 812.6, spot_contract: 'au2612', shfe_iv: 22.1, sge_iv: 21.8, sge_1w: 20.9, sge_3m: 22.2, sge_6m: 22.5, sge_1y: 22.9, sge_1m_rr25: -0.25, sge_1m_bf25: 0.58, hv20: 17.8, iv_percentile: 18.0, iv_rank: 15.0, cross_spread: -0.3, term_slope: 2.0, term_regime: 'Contango', signal: 'Watch buy', signal_strength: '中', signal_reason: '示例快照：SHFE IV 分位 ≤ 20%，进入低波观察区。', data_source: 'Local Sample', quality_status: '正常', anomaly_flags: '', missing_fields: '' },
    { date: '2026-11-24', spot: 786.5, spot_contract: 'au2612', shfe_iv: 26.5, sge_iv: 25.4, sge_1w: 24.8, sge_3m: 25.6, sge_6m: 25.7, sge_1y: 25.9, sge_1m_rr25: -0.82, sge_1m_bf25: 0.71, hv20: 21.5, iv_percentile: 62.0, iv_rank: 58.0, cross_spread: -1.1, term_slope: 1.1, term_regime: 'Contango', signal: 'Neutral', signal_strength: '低', signal_reason: '示例快照：未触发阈值。', data_source: 'Local Sample', quality_status: '正常', anomaly_flags: '', missing_fields: '' }
  ];

  const state = {
    mode: 'loading', // 'live' | 'imported' | 'sample'
    payload: null,
    rows: [],
    range: '3M',
    volSeries: { shfe: true, sge: true, hv20: true, thresholds: true, signals: true },
    priceSeries: { ma20: true, ma60: true, signals: true },
    tsTab: 'sge-term',
    episodeTab: 'Watch buy',
    expandedDate: null,
    tableLimit: 30,
    filters: { start: '', end: '', venue: 'ALL', signal: 'ALL', anomalyOnly: false, missingOnly: false },
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => [...document.querySelectorAll(sel)];

  const num = (v) => {
    if (v === null || v === undefined || v === '') return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  };

  const fmt = (v, digits = 2, suffix = '') => {
    const n = num(v);
    return n === null ? '—' : `${n.toFixed(digits)}${suffix}`;
  };

  const fmtSigned = (v, digits = 2, suffix = '') => {
    const n = num(v);
    if (n === null) return '—';
    return `${n >= 0 ? '+' : '−'}${Math.abs(n).toFixed(digits)}${suffix}`;
  };

  const fmtDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
  };

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const showToast = (msg) => {
    const el = $('#toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('show');
    window.clearTimeout(showToast._t);
    showToast._t = window.setTimeout(() => el.classList.remove('show'), 2800);
  };

  const signalTone = (sig) => {
    if (sig === 'Risk alert') return 'red';
    if (sig === 'Watch buy') return 'green';
    if (sig === 'Reduce') return 'gold';
    return 'muted';
  };

  const signalLabelZh = (sig) => {
    if (sig === 'Risk alert') return '波动率风险预警';
    if (sig === 'Watch buy') return '低波买入观察';
    if (sig === 'Reduce') return '高波回落减仓';
    return '中性常规跟踪';
  };

  const signalHorizon = (sig) => {
    if (sig === 'Risk alert') return '3–5 个交易日（控制杠杆）';
    if (sig === 'Watch buy') return '10–20 个交易日（观察布局）';
    if (sig === 'Reduce') return '5–15 个交易日（逢高锁利）';
    return '持续日频跟踪';
  };

  const normalizeRow = (raw) => {
    const shfe = num(raw.shfe_iv ?? raw.shfe);
    const sge = num(raw.sge_iv ?? raw.sge);
    const spread = num(raw.cross_spread) ?? (sge !== null && shfe !== null ? Number((sge - shfe).toFixed(2)) : null);
    return {
      date: String(raw.date || '').slice(0, 10),
      spot: num(raw.spot),
      spot_contract: raw.spot_contract || '',
      shfe_iv: shfe,
      sge_iv: sge,
      sge_1w: num(raw.sge_1w),
      sge_3m: num(raw.sge_3m),
      sge_6m: num(raw.sge_6m),
      sge_1y: num(raw.sge_1y),
      sge_1m_rr25: num(raw.sge_1m_rr25),
      sge_1m_bf25: num(raw.sge_1m_bf25),
      ma20: num(raw.ma20),
      ma60: num(raw.ma60),
      hv20: num(raw.hv20),
      iv_percentile: num(raw.iv_percentile),
      iv_rank: num(raw.iv_rank),
      cross_spread: spread,
      term_slope: num(raw.term_slope),
      term_regime: raw.term_regime || '',
      spot_change_1d_pct: num(raw.spot_change_1d_pct),
      shfe_iv_change_1d: num(raw.shfe_iv_change_1d),
      shfe_iv_change_5d: num(raw.shfe_iv_change_5d),
      shfe_iv_change_20d: num(raw.shfe_iv_change_20d),
      sge_iv_change_1d: num(raw.sge_iv_change_1d),
      sge_iv_change_5d: num(raw.sge_iv_change_5d),
      sge_iv_change_20d: num(raw.sge_iv_change_20d),
      signal: raw.signal || 'Neutral',
      signal_strength: raw.signal_strength || '低',
      signal_reason: raw.signal_reason || '',
      fwd_ret_20d: num(raw.fwd_ret_20d),
      fwd_ret_60d: num(raw.fwd_ret_60d),
      data_source: raw.data_source || 'SHFE+SGE Official',
      quality_status: raw.quality_status || (sge === null || shfe === null ? '缺失字段' : '正常'),
      anomaly_flags: raw.anomaly_flags || '',
      missing_fields: raw.missing_fields || '',
    };
  };

  // Recompute basic derived fields when a user imports a minimal CSV in browser
  const enrichImportedRows = (rows) => {
    const sorted = [...rows].sort((a, b) => a.date.localeCompare(b.date));
    const shfeHist = [];
    for (let i = 0; i < sorted.length; i += 1) {
      const r = sorted[i];
      if (r.ma20 === null && i >= 19) {
        const slice = sorted.slice(i - 19, i + 1).map((x) => x.spot).filter((x) => x !== null);
        if (slice.length === 20) r.ma20 = Number((slice.reduce((a, b) => a + b, 0) / 20).toFixed(2));
      }
      if (r.ma60 === null && i >= 59) {
        const slice = sorted.slice(i - 59, i + 1).map((x) => x.spot).filter((x) => x !== null);
        if (slice.length === 60) r.ma60 = Number((slice.reduce((a, b) => a + b, 0) / 60).toFixed(2));
      }
      if (r.spot_change_1d_pct === null && i >= 1 && sorted[i - 1].spot > 0 && r.spot !== null) {
        r.spot_change_1d_pct = Number(((r.spot / sorted[i - 1].spot - 1) * 100).toFixed(2));
      }
      if (r.shfe_iv !== null) {
        shfeHist.push(r.shfe_iv);
        const win = shfeHist.slice(-252);
        if (r.iv_percentile === null) {
          r.iv_percentile = Number(((win.filter((x) => x <= r.shfe_iv).length / win.length) * 100).toFixed(2));
        }
        if (r.iv_rank === null) {
          const lo = Math.min(...win);
          const hi = Math.max(...win);
          r.iv_rank = hi > lo ? Number((((r.shfe_iv - lo) / (hi - lo)) * 100).toFixed(2)) : 50;
        }
      }
      const delta = (field, lag) => (i >= lag && r[field] !== null && sorted[i - lag][field] !== null ? Number((r[field] - sorted[i - lag][field]).toFixed(2)) : null);
      if (r.shfe_iv_change_1d === null) r.shfe_iv_change_1d = delta('shfe_iv', 1);
      if (r.shfe_iv_change_5d === null) r.shfe_iv_change_5d = delta('shfe_iv', 5);
      if (r.shfe_iv_change_20d === null) r.shfe_iv_change_20d = delta('shfe_iv', 20);
      if (r.sge_iv_change_1d === null) r.sge_iv_change_1d = delta('sge_iv', 1);
      if (r.sge_iv_change_5d === null) r.sge_iv_change_5d = delta('sge_iv', 5);
      if (r.sge_iv_change_20d === null) r.sge_iv_change_20d = delta('sge_iv', 20);
      if (r.fwd_ret_20d === null && i + 20 < sorted.length && r.spot > 0) {
        r.fwd_ret_20d = Number(((sorted[i + 20].spot / r.spot - 1) * 100).toFixed(2));
      }
      if (r.fwd_ret_60d === null && i + 60 < sorted.length && r.spot > 0) {
        r.fwd_ret_60d = Number(((sorted[i + 60].spot / r.spot - 1) * 100).toFixed(2));
      }
    }
    return sorted;
  };

  const getRangeRows = () => {
    const n = state.rows.length;
    if (!n) return [];
    const map = { '1M': 22, '3M': 66, '6M': 132, '1Y': 252, ALL: n };
    const take = map[state.range] || n;
    return state.rows.slice(-take);
  };

  const quantile = (arr, q) => {
    if (!arr.length) return null;
    const s = [...arr].sort((a, b) => a - b);
    const idx = Math.max(0, Math.min(s.length - 1, Math.floor((s.length - 1) * q)));
    return s[idx];
  };

  const pctChange = (cur, prev) => {
    if (cur === null || prev === null || prev === 0) return null;
    return ((cur / prev) - 1) * 100;
  };

  const deltaClass = (v, invert = false) => {
    if (v === null) return '';
    if (v === 0) return 'neutral';
    const pos = invert ? v < 0 : v > 0;
    return pos ? 'positive' : 'negative';
  };

  /* ---------------- Health Bar & Alerts ---------------- */
  const renderHealth = () => {
    const rows = state.rows;
    const latest = rows[rows.length - 1];
    const generatedAt = state.payload?.generated_at || null;
    const ageHours = generatedAt ? (Date.now() - new Date(generatedAt).getTime()) / 36e5 : null;
    const warnings = state.payload?.quality?.warnings || [];
    const marketStatus = state.payload?.market_status || null;
    const marketClosed = marketStatus?.status === 'market_closed';
    const noAfternoonAuction = marketStatus?.status === 'no_afternoon_auction';
    // A market-closed day retains the last valid data; it is not stale data.
    const stale = state.mode === 'live' && !marketClosed && ageHours !== null && ageHours > 72; // allow weekend window

    $('#top-eyebrow').textContent = `每日研究简报 · 最新交易日 ${latest?.date || '—'} · 共 ${rows.length} 个交易日`;

    const dot = $('#data-status-dot');
    const pill = $('#data-health-pill');
    const banner = $('#alert-banner');
    const bannerText = $('#alert-banner-text');
    const bannerBtn = $('#alert-action-btn');
    const resetBtn = $('#reset-live-btn');

    resetBtn.style.display = state.mode === 'imported' ? 'inline-flex' : 'none';
    banner.className = 'alert-banner';
    bannerBtn.style.display = 'none';

    if (state.mode === 'live') {
      if (stale) {
        dot.className = 'status-dot error';
        pill.textContent = `数据延迟 (${Math.round(ageHours)}h)`;
        banner.classList.add('show', 'error');
        bannerText.textContent = `⚠ 检测到自动更新数据距今已超过 ${Math.round(ageHours)} 小时，请检查 GitHub Actions 调度日志或确认是否为节假日休市。`;
      } else if (marketClosed) {
        dot.className = 'status-dot live';
        pill.textContent = '休市（保留上一有效数据）';
        banner.classList.add('show');
        bannerText.textContent = `ℹ ${marketStatus.date} 休市，当前显示上一有效交易日 ${marketStatus.last_valid_date || latest?.date || '—'} 的数据。`;
      } else {
        dot.className = 'status-dot live';
        pill.textContent = '实盘自动更新正常';
        if (noAfternoonAuction) {
          banner.classList.add('show');
          bannerText.textContent = `ℹ ${marketStatus.date} 无下午拍卖。`;
        } else if (warnings.length) {
          banner.classList.add('show');
          bannerText.textContent = `ℹ 数据源运行提示：${warnings[0]}`;
        }
      }
      $('#sidebar-mode-title').textContent = '官方实盘数据';
      $('#sidebar-mode-desc').textContent = `已加载 SHFE 与 SGE 官方数据（${rows[0]?.date || '—'} 至 ${latest?.date || '—'}），每日自动更新校验。`;
    } else if (state.mode === 'imported') {
      dot.className = 'status-dot';
      pill.textContent = '浏览器导入快照';
      banner.classList.add('show');
      bannerText.textContent = `当前正在查看浏览器本地导入的 CSV 数据（${rows.length} 条记录），已暂存本地。可随时点击右侧按钮恢复线上官方实盘数据。`;
      bannerBtn.style.display = 'inline-flex';
      $('#sidebar-mode-title').textContent = '本地 CSV 快照';
      $('#sidebar-mode-desc').textContent = '浏览器已缓存自定义导入数据，点击顶部「恢复线上自动数据」即可切回官方流。';
    } else {
      dot.className = 'status-dot error';
      pill.textContent = '示例数据（非实盘）';
      banner.classList.add('show', 'error');
      bannerText.textContent = '⚠ 未能加载 ../data/latest.json（可能是直接以 file:// 打开）。当前显示内置示例快照，请通过本地服务器或 GitHub Pages 访问实盘数据。';
      $('#sidebar-mode-title').textContent = '示例数据模式';
      $('#sidebar-mode-desc').textContent = '当前非实盘数据，仅供验证页面交互。';
    }

    $('#data-latest-date').textContent = latest?.date || '—';
    $('#data-refresh-time').textContent = state.mode === 'live' ? fmtDateTime(generatedAt) : state.mode === 'imported' ? '浏览器导入' : '内置示例';
    $('#data-source').textContent = state.mode === 'live'
      ? `${state.payload?.source || 'SHFE & SGE Official'} · ${rows.length} 行`
      : state.mode === 'imported'
        ? `本地 CSV · ${rows.length} 行`
        : `示例快照 · ${rows.length} 行`;
  };

  /* ---------------- KPI Cards ---------------- */
  const renderKpis = () => {
    const rows = state.rows;
    if (!rows.length) return;
    const latest = rows[rows.length - 1];
    const prev1 = rows[rows.length - 2] || null;
    const prev5 = rows[rows.length - 6] || null;
    const prev20 = rows[rows.length - 21] || null;

    // 1. SHFE 30D IV
    $('#kpi-shfe-iv').textContent = fmt(latest.shfe_iv, 2, '%');
    $('#kpi-shfe-deltas').innerHTML = [
      ['1D', latest.shfe_iv_change_1d],
      ['5D', latest.shfe_iv_change_5d],
      ['20D', latest.shfe_iv_change_20d],
    ].map(([lbl, v]) => `<span>${lbl} <strong class="${deltaClass(v, true)}">${fmtSigned(v, 2, 'pp')}</strong></span>`).join('');
    $('#kpi-shfe-date').textContent = latest.date;

    // 2. IV Percentile + Horizontal Band
    const pct = latest.iv_percentile;
    $('#kpi-percentile').textContent = pct !== null ? `${pct.toFixed(1)}%` : '—';
    $('#kpi-iv-rank-tag').textContent = `IV Rank ${fmt(latest.iv_rank, 1, '%')}`;
    const clamped = pct === null ? 50 : Math.max(0, Math.min(100, pct));
    $('#pct-marker').style.left = `${clamped}%`;
    const pctRegime = pct === null ? '样本不足' : pct <= 20 ? '低波动区间 (≤20%)' : pct >= 80 ? '高波动区间 (≥80%)' : '中性波动区间';
    const pctEl = $('#kpi-pct-regime');
    pctEl.textContent = pctRegime;
    pctEl.className = pct === null ? '' : pct <= 20 ? 'positive' : pct >= 80 ? 'negative' : 'neutral';

    // 3. SGE 1M IV
    $('#kpi-sge-iv').textContent = latest.sge_iv !== null ? fmt(latest.sge_iv, 2, '%') : '缺失';
    $('#kpi-spread-tag').textContent = `价差 ${fmtSigned(latest.cross_spread, 2, 'pp')}`;
    $('#kpi-sge-deltas').innerHTML = [
      ['1D', latest.sge_iv_change_1d],
      ['5D', latest.sge_iv_change_5d],
      ['20D', latest.sge_iv_change_20d],
    ].map(([lbl, v]) => `<span>${lbl} <strong class="${deltaClass(v, true)}">${fmtSigned(v, 2, 'pp')}</strong></span>`).join('');
    $('#kpi-sge-status').textContent = latest.sge_iv !== null ? (latest.term_regime || '已同步') : '未插值（待补录）';

    // 4. HV20 + VRP
    $('#kpi-hv20').textContent = fmt(latest.hv20, 2, '%');
    const vrp = latest.shfe_iv !== null && latest.hv20 !== null ? latest.shfe_iv - latest.hv20 : null;
    $('#kpi-vrp-tag').textContent = `IV−HV ${fmtSigned(vrp, 2, 'pp')}`;
    const hv5 = prev5 && latest.hv20 !== null && prev5.hv20 !== null ? latest.hv20 - prev5.hv20 : null;
    const hv20d = prev20 && latest.hv20 !== null && prev20.hv20 !== null ? latest.hv20 - prev20.hv20 : null;
    $('#kpi-hv-deltas').innerHTML = [
      ['5D', hv5],
      ['20D', hv20d],
    ].map(([lbl, v]) => `<span>${lbl} <strong class="${deltaClass(v, true)}">${fmtSigned(v, 2, 'pp')}</strong></span>`).join('');

    // 5. Spot reference
    $('#kpi-spot').textContent = latest.spot !== null ? latest.spot.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—';
    $('#kpi-contract-tag').textContent = latest.spot_contract ? `${latest.spot_contract.toUpperCase()} · RMB/g` : 'RMB/g';
    const r1 = latest.spot_change_1d_pct ?? pctChange(latest.spot, prev1?.spot ?? null);
    const r5 = pctChange(latest.spot, prev5?.spot ?? null);
    const r20 = pctChange(latest.spot, prev20?.spot ?? null);
    $('#kpi-spot-deltas').innerHTML = [
      ['1D', r1],
      ['5D', r5],
      ['20D', r20],
    ].map(([lbl, v]) => `<span>${lbl} <strong class="${deltaClass(v)}">${fmtSigned(v, 2, '%')}</strong></span>`).join('');
    const maNote = latest.ma20 !== null
      ? (latest.spot >= latest.ma20 ? `高于 MA20 (${latest.ma20.toFixed(1)})` : `低于 MA20 (${latest.ma20.toFixed(1)})`)
      : 'MA20 预热中';
    $('#kpi-ma-status').textContent = maNote;
  };

  /* ---------------- Explainable Signal Decision Card ---------------- */
  const renderDecisionCard = () => {
    const latest = state.rows[state.rows.length - 1];
    if (!latest) return;
    const sig = latest.signal || 'Neutral';
    const tone = signalTone(sig);

    const box = $('#regime-box');
    box.className = `regime-box ${tone}`;
    $('#regime-label').textContent = signalLabelZh(sig);
    const rPill = $('#regime-pill');
    rPill.textContent = sig;
    rPill.className = `pill ${tone}`;

    const strPill = $('#signal-strength-pill');
    strPill.textContent = `信号强度：${latest.signal_strength || '低'}`;
    strPill.className = `pill ${tone}`;

    $('#regime-horizon').textContent = `建议观察周期：${signalHorizon(sig)}`;
    $('#regime-date').textContent = `观测日：${latest.date}`;
    $('#regime-copy').textContent = latest.signal_reason || '未触发主要规则阈值，维持常规监控。';

    $('#signal-percentile').textContent = `SHFE IV 分位 ${fmt(latest.iv_percentile, 1, '%')} · IV Rank ${fmt(latest.iv_rank, 1, '%')}`;
    const pPill = $('#signal-percentile-pill');
    pPill.textContent = latest.iv_percentile !== null && latest.iv_percentile <= 20 ? '低波区' : latest.iv_percentile !== null && latest.iv_percentile >= 80 ? '高波区' : '中性区';
    pPill.className = `pill ${latest.iv_percentile !== null && latest.iv_percentile <= 20 ? 'green' : latest.iv_percentile !== null && latest.iv_percentile >= 80 ? 'red' : 'gold'}`;

    const spread = latest.cross_spread;
    $('#signal-spread').textContent = spread !== null
      ? `SGE ${fmt(latest.sge_iv, 2, '%')} − SHFE ${fmt(latest.shfe_iv, 2, '%')} = ${fmtSigned(spread, 2, 'pp')}`
      : '当日 SGE 数据缺失，无法计算跨市场价差';
    const spPill = $('#signal-spread-pill');
    spPill.textContent = spread === null ? '缺失' : Math.abs(spread) >= 3 ? '明显背离' : spread > 0.5 ? 'SGE 偏高' : spread < -0.5 ? 'SHFE 偏高' : '基本一致';
    spPill.className = `pill ${spread === null ? 'red' : Math.abs(spread) >= 3 ? 'gold' : 'muted'}`;

    $('#signal-impulse').textContent = `SHFE 5D ${fmtSigned(latest.shfe_iv_change_5d, 2, 'pp')} · SGE 5D ${fmtSigned(latest.sge_iv_change_5d, 2, 'pp')}`;
    const impPill = $('#signal-impulse-pill');
    const spike = (latest.shfe_iv_change_5d ?? -99) >= 3 || (latest.sge_iv_change_5d ?? -99) >= 3;
    impPill.textContent = spike ? '扩张预警' : '动能平稳';
    impPill.className = `pill ${spike ? 'red' : 'green'}`;

    const regimeText = latest.term_regime || '—';
    $('#signal-term-skew').textContent = `斜率 (1Y−1W) ${fmtSigned(latest.term_slope, 2, 'pp')} · 1M 25D RR ${fmtSigned(latest.sge_1m_rr25, 2, 'pp')}`;
    const tPill = $('#signal-term-pill');
    tPill.textContent = regimeText;
    tPill.className = `pill ${regimeText === 'Backwardation' ? 'red' : regimeText === 'Contango' ? 'blue' : 'muted'}`;
  };

  /* ---------------- SVG Chart Helpers ---------------- */
  const buildPathSegments = (rows, key, xAt, yAt) => {
    const segs = [];
    let cur = [];
    rows.forEach((r, idx) => {
      const v = r[key];
      if (v === null || v === undefined || !Number.isFinite(v)) {
        if (cur.length) { segs.push(cur); cur = []; }
      } else {
        cur.push([xAt(idx), yAt(v), idx, v]);
      }
    });
    if (cur.length) segs.push(cur);
    return segs;
  };

  const pathFromPoints = (pts) => pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');

  const exportSvgToPng = (wrapSelector, filename) => {
    const svg = $(`${wrapSelector} svg`);
    if (!svg) return showToast('图表尚未渲染');
    const clone = svg.cloneNode(true);
    const vb = (svg.getAttribute('viewBox') || '0 0 820 310').split(/\s+/).map(Number);
    const w = vb[2] || 820;
    const h = vb[3] || 310;
    clone.setAttribute('width', w);
    clone.setAttribute('height', h);
    // Inline CSS variable colors so standalone SVG renders properly on Canvas
    const rootStyle = getComputedStyle(document.documentElement);
    const vars = ['--gold', '--gold-soft', '--teal', '--blue', '--purple', '--red', '--green', '--amber', '--muted', '--text', '--panel', '--line'];
    let markup = new XMLSerializer().serializeToString(clone);
    vars.forEach((v) => {
      const val = rootStyle.getPropertyValue(v).trim();
      if (val) markup = markup.split(`var(${v})`).join(val);
    });
    // Embed minimal SVG classes
    const styleTag = `<style>.grid-line{stroke:#223449;stroke-width:1;stroke-dasharray:3 5}.ref-line{stroke-width:1.1;stroke-dasharray:5 4;opacity:.75}.axis-label{fill:#8da0b8;font-size:10px;font-family:Inter,sans-serif}.chart-line{fill:none;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}.chart-line.dashed{stroke-width:1.6;stroke-dasharray:5 4}.chart-area{opacity:.12}</style>`;
    markup = markup.replace('<svg', `<svg xmlns="http://www.w3.org/2000/svg"`).replace('>', `>${styleTag}`);

    const blob = new Blob([markup], { type: 'image/svg+xml;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      const scale = 2;
      const canvas = document.createElement('canvas');
      canvas.width = w * scale;
      canvas.height = h * scale;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#0e1622';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.scale(scale, scale);
      ctx.drawImage(img, 0, 0, w, h);
      URL.revokeObjectURL(url);
      const a = document.createElement('a');
      a.download = filename;
      a.href = canvas.toDataURL('image/png');
      a.click();
      showToast(`已导出 ${filename}`);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      showToast('导出 PNG 失败');
    };
    img.src = url;
  };

  const attachHoverCrosshair = (wrapEl, svgEl, tooltipEl, count, pad, width, height, renderTipHtml) => {
    if (!count) return;
    const xline = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    xline.setAttribute('class', 'crosshair-line');
    xline.setAttribute('y1', String(pad.top));
    xline.setAttribute('y2', String(height - pad.bottom));
    xline.style.display = 'none';
    svgEl.appendChild(xline);

    const plotW = width - pad.left - pad.right;
    const onMove = (evt) => {
      const rect = svgEl.getBoundingClientRect();
      if (!rect.width) return;
      const relX = ((evt.clientX - rect.left) / rect.width) * width;
      const frac = Math.max(0, Math.min(1, (relX - pad.left) / Math.max(plotW, 1)));
      const idx = Math.round(frac * Math.max(count - 1, 0));
      const snapX = pad.left + (idx * plotW) / Math.max(count - 1, 1);

      xline.setAttribute('x1', snapX.toFixed(1));
      xline.setAttribute('x2', snapX.toFixed(1));
      xline.style.display = 'block';

      tooltipEl.innerHTML = renderTipHtml(idx);
      tooltipEl.classList.add('visible');

      const pxX = (snapX / width) * rect.width;
      const tipW = tooltipEl.offsetWidth || 220;
      const leftPos = pxX + 14 + tipW > rect.width ? Math.max(8, pxX - tipW - 14) : pxX + 14;
      tooltipEl.style.left = `${leftPos}px`;
      tooltipEl.style.top = '10px';
    };

    const onLeave = () => {
      xline.style.display = 'none';
      tooltipEl.classList.remove('visible');
    };

    svgEl.addEventListener('mousemove', onMove);
    svgEl.addEventListener('mouseleave', onLeave);
    svgEl.addEventListener('touchmove', (e) => { if (e.touches[0]) onMove(e.touches[0]); }, { passive: true });
    svgEl.addEventListener('touchend', onLeave);
  };

  /* ---------------- Module 1: Volatility & Signal Chart ---------------- */
  const renderVolChart = () => {
    const wrap = $('#vol-chart-wrap');
    const tooltip = $('#vol-tooltip');
    const rows = getRangeRows();
    if (!rows.length) return;

    const width = 820;
    const height = 310;
    const pad = { left: 44, right: 16, top: 18, bottom: 32 };
    const xAt = (i) => pad.left + (i * (width - pad.left - pad.right)) / Math.max(rows.length - 1, 1);

    const activeSeries = [
      { key: 'shfe_iv', id: 'shfe', label: 'SHFE 30D IV', color: 'var(--gold)', area: true },
      { key: 'sge_iv', id: 'sge', label: 'SGE 1M IV', color: 'var(--teal)', area: false },
      { key: 'hv20', id: 'hv20', label: 'HV20', color: 'var(--purple)', dashed: true },
    ].filter((s) => state.volSeries[s.id]);

    const vals = [];
    activeSeries.forEach((s) => rows.forEach((r) => { if (r[s.key] !== null) vals.push(r[s.key]); }));

    // Trailing 252D SHFE IV empirical 20% and 80% threshold levels
    const trailingShfe = state.rows.slice(-252).map((r) => r.shfe_iv).filter((v) => v !== null);
    const q20 = quantile(trailingShfe, 0.2);
    const q80 = quantile(trailingShfe, 0.8);
    if (state.volSeries.thresholds && q20 !== null && q80 !== null) {
      vals.push(q20, q80);
    }

    const rawMin = vals.length ? Math.min(...vals) : 10;
    const rawMax = vals.length ? Math.max(...vals) : 35;
    const span = Math.max(rawMax - rawMin, 4);
    const min = Math.max(0, Math.floor((rawMin - span * 0.14) * 2) / 2);
    const max = Math.ceil((rawMax + span * 0.14) * 2) / 2;
    const yAt = (v) => pad.top + ((max - v) * (height - pad.top - pad.bottom)) / (max - min || 1);

    const gridSvg = [0, 1, 2, 3, 4].map((step) => {
      const y = pad.top + (step * (height - pad.top - pad.bottom)) / 4;
      const val = max - ((max - min) * step) / 4;
      return `<line class="grid-line" x1="${pad.left}" y1="${y.toFixed(1)}" x2="${width - pad.right}" y2="${y.toFixed(1)}"/><text class="axis-label" x="2" y="${(y + 3).toFixed(1)}">${val.toFixed(1)}%</text>`;
    }).join('');

    const stepX = Math.max(1, Math.ceil(rows.length / 6));
    const xLabels = rows.map((r, i) => {
      if (i !== 0 && i !== rows.length - 1 && i % stepX !== 0) return '';
      const x = xAt(i);
      return `<text class="axis-label" x="${Math.max(pad.left, Math.min(width - 42, x - 20)).toFixed(1)}" y="${height - 8}">${r.date.slice(2)}</text>`;
    }).join('');

    let threshSvg = '';
    if (state.volSeries.thresholds && q20 !== null && q80 !== null) {
      const y20 = yAt(q20);
      const y80 = yAt(q80);
      threshSvg = `
        <line class="ref-line" x1="${pad.left}" y1="${y20.toFixed(1)}" x2="${width - pad.right}" y2="${y20.toFixed(1)}" stroke="var(--green)"/>
        <text class="axis-label" text-anchor="end" x="${width - pad.right}" y="${(y20 - 4).toFixed(1)}" fill="var(--green)">20%分位 ${q20.toFixed(1)}%</text>
        <line class="ref-line" x1="${pad.left}" y1="${y80.toFixed(1)}" x2="${width - pad.right}" y2="${y80.toFixed(1)}" stroke="var(--red)"/>
        <text class="axis-label" text-anchor="end" x="${width - pad.right}" y="${(y80 - 4).toFixed(1)}" fill="var(--red)">80%分位 ${q80.toFixed(1)}%</text>
      `;
    }

    // Anomaly & gap vertical bands
    const gapSvg = rows.map((r, i) => {
      if (r.quality_status === '正常') return '';
      const x = xAt(i);
      const stroke = r.quality_status === '异常跳变' ? 'var(--red)' : 'var(--amber)';
      return `<line x1="${x.toFixed(1)}" y1="${pad.top}" x2="${x.toFixed(1)}" y2="${height - pad.bottom}" stroke="${stroke}" stroke-width="1" stroke-dasharray="2 3" opacity="0.45"/>`;
    }).join('');

    const seriesSvg = activeSeries.map((s) => {
      const segs = buildPathSegments(rows, s.key, xAt, yAt);
      return segs.map((pts) => {
        const d = pathFromPoints(pts);
        const area = s.area && pts.length > 1
          ? `<path class="chart-area" d="${d} L ${pts[pts.length - 1][0].toFixed(1)},${height - pad.bottom} L ${pts[0][0].toFixed(1)},${height - pad.bottom} Z" fill="${s.color}"/>`
          : '';
        const dots = rows.length <= 45
          ? pts.map((p) => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="2.6" fill="${s.color}" stroke="var(--panel)" stroke-width="1.2"/>`).join('')
          : '';
        return `${area}<path class="chart-line ${s.dashed ? 'dashed' : ''}" d="${d}" stroke="${s.color}"/>${dots}`;
      }).join('');
    }).join('');

    // Signal markers (discrete episode starts or all distinct changes to avoid clutter)
    let sigSvg = '';
    if (state.volSeries.signals) {
      sigSvg = rows.map((r, i) => {
        if (r.signal === 'Neutral' || r.shfe_iv === null) return '';
        const prevSig = i > 0 ? rows[i - 1].signal : null;
        if (prevSig === r.signal && rows.length > 35) return '';
        const x = xAt(i);
        const y = yAt(r.shfe_iv);
        if (r.signal === 'Watch buy') {
          return `<polygon points="${x},${y - 7} ${x - 5.5},${y + 4} ${x + 5.5},${y + 4}" fill="var(--green)" stroke="#081018" stroke-width="1.2"/>`;
        }
        if (r.signal === 'Risk alert') {
          return `<polygon points="${x},${y - 6.5} ${x + 5.5},${y} ${x},${y + 6.5} ${x - 5.5},${y}" fill="var(--red)" stroke="#081018" stroke-width="1.2"/>`;
        }
        if (r.signal === 'Reduce') {
          return `<polygon points="${x},${y + 7} ${x - 5.5},${y - 4} ${x + 5.5},${y - 4}" fill="var(--amber)" stroke="#081018" stroke-width="1.2"/>`;
        }
        return '';
      }).join('');
    }

    const oldSvg = wrap.querySelector('svg');
    if (oldSvg) oldSvg.remove();
    wrap.insertAdjacentHTML(
      'afterbegin',
      `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="波动率走势图">${gridSvg}${gapSvg}${threshSvg}${seriesSvg}${sigSvg}${xLabels}</svg>`
    );

    const svgEl = wrap.querySelector('svg');
    attachHoverCrosshair(wrap, svgEl, tooltip, rows.length, pad, width, height, (idx) => {
      const r = rows[idx];
      return `
        <div class="tt-date"><span>${r.date}</span><span class="pill ${signalTone(r.signal)}">${esc(r.signal)}</span></div>
        <div class="tt-row"><span>SHFE 30D IV</span><strong style="color:var(--gold-soft)">${fmt(r.shfe_iv, 2, '%')}</strong></div>
        <div class="tt-row"><span>SGE 1M IV</span><strong style="color:var(--teal)">${fmt(r.sge_iv, 2, '%')}</strong></div>
        <div class="tt-row"><span>跨市场价差</span><strong>${fmtSigned(r.cross_spread, 2, 'pp')}</strong></div>
        <div class="tt-row"><span>HV20</span><strong style="color:var(--purple)">${fmt(r.hv20, 2, '%')}</strong></div>
        <div class="tt-row"><span>IV 分位 / 参考价</span><strong>${fmt(r.iv_percentile, 1, '%')} · ${fmt(r.spot, 2)}</strong></div>
        <div class="tt-foot">来源：${esc(r.data_source)} · 质量：${esc(r.quality_status)}</div>
      `;
    });

    const latest = rows[rows.length - 1];
    $('#vol-chart-summary').textContent = `波动率图区间 ${rows[0].date} 至 ${latest.date}，最新 SHFE 30D IV ${fmt(latest.shfe_iv, 2, '%')}，SGE 1M IV ${fmt(latest.sge_iv, 2, '%')}，HV20 ${fmt(latest.hv20, 2, '%')}。`;
  };

  /* ---------------- Module 2: Price + MA20 / MA60 Chart ---------------- */
  const renderPriceChart = () => {
    const wrap = $('#price-chart-wrap');
    const tooltip = $('#price-tooltip');
    const rows = getRangeRows();
    if (!rows.length) return;

    $('#price-range-note').textContent = `区间 ${rows[0].date} ~ ${rows[rows.length - 1].date} (${rows.length} 交易日)`;

    const width = 560;
    const height = 265;
    const pad = { left: 46, right: 14, top: 16, bottom: 30 };
    const xAt = (i) => pad.left + (i * (width - pad.left - pad.right)) / Math.max(rows.length - 1, 1);

    const series = [
      { key: 'spot', label: '黄金参考价', color: 'var(--blue)', area: true },
      ...(state.priceSeries.ma20 ? [{ key: 'ma20', label: 'MA20', color: 'var(--gold)', dashed: true }] : []),
      ...(state.priceSeries.ma60 ? [{ key: 'ma60', label: 'MA60', color: 'var(--teal)', dashed: true }] : []),
    ];

    const vals = [];
    series.forEach((s) => rows.forEach((r) => { if (r[s.key] !== null) vals.push(r[s.key]); }));
    const rawMin = vals.length ? Math.min(...vals) : 600;
    const rawMax = vals.length ? Math.max(...vals) : 900;
    const span = Math.max(rawMax - rawMin, 10);
    const min = rawMin - span * 0.12;
    const max = rawMax + span * 0.12;
    const yAt = (v) => pad.top + ((max - v) * (height - pad.top - pad.bottom)) / (max - min || 1);

    const gridSvg = [0, 1, 2, 3, 4].map((step) => {
      const y = pad.top + (step * (height - pad.top - pad.bottom)) / 4;
      const val = max - ((max - min) * step) / 4;
      return `<line class="grid-line" x1="${pad.left}" y1="${y.toFixed(1)}" x2="${width - pad.right}" y2="${y.toFixed(1)}"/><text class="axis-label" x="2" y="${(y + 3).toFixed(1)}">${val.toFixed(0)}</text>`;
    }).join('');

    const stepX = Math.max(1, Math.ceil(rows.length / 5));
    const xLabels = rows.map((r, i) => {
      if (i !== 0 && i !== rows.length - 1 && i % stepX !== 0) return '';
      return `<text class="axis-label" x="${Math.max(pad.left, Math.min(width - 42, xAt(i) - 18)).toFixed(1)}" y="${height - 8}">${r.date.slice(2)}</text>`;
    }).join('');

    const linesSvg = series.map((s) => {
      const segs = buildPathSegments(rows, s.key, xAt, yAt);
      return segs.map((pts) => {
        const d = pathFromPoints(pts);
        const area = s.area && pts.length > 1
          ? `<path class="chart-area" d="${d} L ${pts[pts.length - 1][0].toFixed(1)},${height - pad.bottom} L ${pts[0][0].toFixed(1)},${height - pad.bottom} Z" fill="${s.color}"/>`
          : '';
        return `${area}<path class="chart-line ${s.dashed ? 'dashed' : ''}" d="${d}" stroke="${s.color}"/>`;
      }).join('');
    }).join('');

    let sigSvg = '';
    if (state.priceSeries.signals) {
      sigSvg = rows.map((r, i) => {
        if (r.signal === 'Neutral' || r.spot === null) return '';
        if (i > 0 && rows[i - 1].signal === r.signal && rows.length > 35) return '';
        const x = xAt(i);
        const y = yAt(r.spot);
        if (r.signal === 'Watch buy') return `<polygon points="${x},${y - 6.5} ${x - 5},${y + 4} ${x + 5},${y + 4}" fill="var(--green)" stroke="#081018" stroke-width="1.2"/>`;
        if (r.signal === 'Risk alert') return `<polygon points="${x},${y - 6} ${x + 5},${y} ${x},${y + 6} ${x - 5},${y}" fill="var(--red)" stroke="#081018" stroke-width="1.2"/>`;
        if (r.signal === 'Reduce') return `<polygon points="${x},${y + 6.5} ${x - 5},${y - 4} ${x + 5},${y - 4}" fill="var(--amber)" stroke="#081018" stroke-width="1.2"/>`;
        return '';
      }).join('');
    }

    const oldSvg = wrap.querySelector('svg');
    if (oldSvg) oldSvg.remove();
    wrap.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="价格与均线图">${gridSvg}${linesSvg}${sigSvg}${xLabels}</svg>`);

    attachHoverCrosshair(wrap, wrap.querySelector('svg'), tooltip, rows.length, pad, width, height, (idx) => {
      const r = rows[idx];
      return `
        <div class="tt-date"><span>${r.date}</span><span class="pill ${signalTone(r.signal)}">${esc(r.signal)}</span></div>
        <div class="tt-row"><span>黄金参考价 (${esc(r.spot_contract.toUpperCase() || 'AU')})</span><strong style="color:var(--blue)">${fmt(r.spot, 2)}</strong></div>
        <div class="tt-row"><span>MA20 / MA60</span><strong>${fmt(r.ma20, 2)} / ${fmt(r.ma60, 2)}</strong></div>
        <div class="tt-row"><span>日涨跌</span><strong>${fmtSigned(r.spot_change_1d_pct, 2, '%')}</strong></div>
        <div class="tt-row"><span>后续 20D / 60D</span><strong>${fmtSigned(r.fwd_ret_20d, 2, '%')} / ${fmtSigned(r.fwd_ret_60d, 2, '%')}</strong></div>
      `;
    });
  };

  /* ---------------- Module 3: Term Structure & Skew ---------------- */
  const renderTermStructure = () => {
    const wrap = $('#ts-chart-wrap');
    const tooltip = $('#ts-tooltip');
    const ts = state.payload?.term_structure || {};
    const latestRow = state.rows[state.rows.length - 1] || {};

    // Top 4 strip metrics
    const sgeLatest = ts.sge_latest || null;
    const sgePts = sgeLatest?.points || [];
    const p1w = sgePts.find((p) => p.tenor === '1W');
    const p1m = sgePts.find((p) => p.tenor === '1M');
    const p1y = sgePts.find((p) => p.tenor === '1Y');

    const slope = p1y && p1w ? p1y.atmf - p1w.atmf : latestRow.term_slope;
    const regime = slope === null ? '—' : slope >= 0.5 ? 'Contango (远高)' : slope <= -0.5 ? 'Backwardation (近高)' : 'Flat (平坦)';
    const regEl = $('#ts-regime');
    regEl.textContent = regime;
    regEl.className = slope === null ? '' : slope >= 0.5 ? 'positive' : slope <= -0.5 ? 'negative' : 'neutral';

    $('#ts-slope').textContent = fmtSigned(slope, 2, 'pp');
    $('#ts-rr25').textContent = fmtSigned(p1m?.rr_25d ?? latestRow.sge_1m_rr25, 2, 'pp');
    $('#ts-bf25').textContent = fmtSigned(p1m?.bf_25d ?? latestRow.sge_1m_bf25, 2, 'pp');

    const width = 560;
    const height = 265;
    const pad = { left: 48, right: 20, top: 28, bottom: 32 };

    const oldSvg = wrap.querySelector('svg');
    if (oldSvg) oldSvg.remove();

    if (state.tsTab === 'sge-term') {
      const basePts = sgePts.length ? sgePts : [
        { tenor: '1W', atmf: latestRow.sge_1w },
        { tenor: '1M', atmf: latestRow.sge_iv },
        { tenor: '3M', atmf: latestRow.sge_3m },
        { tenor: '6M', atmf: latestRow.sge_6m },
        { tenor: '1Y', atmf: latestRow.sge_1y },
      ].filter((x) => x.atmf !== null);

      if (!basePts.length) {
        wrap.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${width} ${height}"><text x="180" y="135" fill="#8495aa" font-size="13">暂无 SGE 多期限结构数据</text></svg>`);
        return;
      }

      const prev5 = ts.sge_comparisons?.prev_5d;
      const prev20 = ts.sge_comparisons?.prev_20d;
      const labels = basePts.map((p) => p.tenor);
      const mapCurve = (curve) => labels.map((t) => curve?.points?.find((x) => x.tenor === t)?.atmf ?? null);
      const curVals = basePts.map((p) => p.atmf);
      const v5 = prev5 ? mapCurve(prev5) : [];
      const v20 = prev20 ? mapCurve(prev20) : [];

      const allVals = [...curVals, ...v5, ...v20].filter((v) => v !== null);
      const rawMin = Math.min(...allVals);
      const rawMax = Math.max(...allVals);
      const span = Math.max(rawMax - rawMin, 2);
      const min = Math.floor((rawMin - span * 0.2) * 2) / 2;
      const max = Math.ceil((rawMax + span * 0.2) * 2) / 2;
      const xAt = (i) => pad.left + (i * (width - pad.left - pad.right)) / Math.max(labels.length - 1, 1);
      const yAt = (v) => pad.top + ((max - v) * (height - pad.top - pad.bottom)) / (max - min || 1);

      const grid = [0, 1, 2, 3, 4].map((st) => {
        const y = pad.top + (st * (height - pad.top - pad.bottom)) / 4;
        return `<line class="grid-line" x1="${pad.left}" y1="${y.toFixed(1)}" x2="${width - pad.right}" y2="${y.toFixed(1)}"/><text class="axis-label" x="2" y="${(y + 3).toFixed(1)}">${(max - ((max - min) * st) / 4).toFixed(1)}%</text>`;
      }).join('');

      const xAxis = labels.map((lbl, i) => `<text class="axis-label" x="${(xAt(i) - 10).toFixed(1)}" y="${height - 9}">${lbl}</text>`).join('');

      const drawCurve = (arr, color, dashed = false, showLabels = false) => {
        const pts = arr.map((v, i) => (v === null ? null : [xAt(i), yAt(v), v, i])).filter(Boolean);
        if (!pts.length) return '';
        const d = pathFromPoints(pts);
        const dots = pts.map((p, idx) => {
          const anchor = idx === 0 ? 'start' : idx === pts.length - 1 ? 'end' : 'middle';
          const dx = idx === 0 ? 4 : idx === pts.length - 1 ? -4 : 0;
          const valLbl = showLabels ? `<text class="axis-label" text-anchor="${anchor}" x="${(p[0] + dx).toFixed(1)}" y="${(p[1] - 9).toFixed(1)}" fill="${color}">${p[2].toFixed(2)}%</text>` : '';
          return `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="${dashed ? 2.5 : 4.2}" fill="${color}" stroke="#0b121d" stroke-width="1.5"/>${valLbl}`;
        }).join('');
        return `<path class="chart-line ${dashed ? 'dashed' : ''}" d="${d}" stroke="${color}"/>${dots}`;
      };

      const legend = `
        <text class="axis-label" x="${pad.left}" y="12" fill="var(--teal)">● 最新 (${sgeLatest?.date || latestRow.date})</text>
        ${prev5 ? `<text class="axis-label" x="${pad.left + 125}" y="12" fill="var(--gold)">--- 5日前 (${prev5.date})</text>` : ''}
        ${prev20 ? `<text class="axis-label" x="${pad.left + 260}" y="12" fill="var(--purple)">--- 20日前 (${prev20.date})</text>` : ''}
      `;

      wrap.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${width} ${height}">${grid}${legend}${drawCurve(v20, 'var(--purple)', true)}${drawCurve(v5, 'var(--gold)', true)}${drawCurve(curVals, 'var(--teal)', false, true)}${xAxis}</svg>`);

      attachHoverCrosshair(wrap, wrap.querySelector('svg'), tooltip, labels.length, pad, width, height, (idx) => {
        const pt = basePts[idx];
        return `
          <div class="tt-date"><span>SGE OAu99.99 · ${pt.tenor}</span><span>${sgeLatest?.date || latestRow.date}</span></div>
          <div class="tt-row"><span>最新 ATMF</span><strong style="color:var(--teal)">${fmt(pt.atmf, 2, '%')}</strong></div>
          <div class="tt-row"><span>5日前 / 20日前</span><strong>${fmt(v5[idx], 2, '%')} / ${fmt(v20[idx], 2, '%')}</strong></div>
          <div class="tt-row"><span>25D Call / Put</span><strong>${fmt(pt.call_25d, 2, '%')} / ${fmt(pt.put_25d, 2, '%')}</strong></div>
          <div class="tt-row"><span>25D RR / BF</span><strong>${fmtSigned(pt.rr_25d, 2, 'pp')} / ${fmtSigned(pt.bf_25d, 2, 'pp')}</strong></div>
        `;
      });
    } else if (state.tsTab === 'sge-skew') {
      // Volatility Smile for 1M and 3M: 10D Put, 25D Put, ATMF, 25D Call, 10D Call
      const m1 = sgePts.find((p) => p.tenor === '1M');
      const m3 = sgePts.find((p) => p.tenor === '3M');
      const m1y = sgePts.find((p) => p.tenor === '1Y');
      const strikes = ['10D Put', '25D Put', 'ATMF', '25D Call', '10D Call'];
      const extractSmile = (p) => (p ? [p.put_10d, p.put_25d, p.atmf, p.call_25d, p.call_10d] : []);
      const s1 = extractSmile(m1);
      const s3 = extractSmile(m3);
      const sy = extractSmile(m1y);
      const all = [...s1, ...s3, ...sy].filter((v) => v !== null && v !== undefined);
      if (!all.length) {
        wrap.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${width} ${height}"><text x="180" y="135" fill="#8495aa" font-size="13">暂无 SGE 25D/10D 偏度数据</text></svg>`);
        return;
      }
      const rawMin = Math.min(...all);
      const rawMax = Math.max(...all);
      const span = Math.max(rawMax - rawMin, 2);
      const min = Math.floor((rawMin - span * 0.18) * 2) / 2;
      const max = Math.ceil((rawMax + span * 0.18) * 2) / 2;
      const xAt = (i) => pad.left + (i * (width - pad.left - pad.right)) / (strikes.length - 1);
      const yAt = (v) => pad.top + ((max - v) * (height - pad.top - pad.bottom)) / (max - min || 1);

      const grid = [0, 1, 2, 3, 4].map((st) => {
        const y = pad.top + (st * (height - pad.top - pad.bottom)) / 4;
        return `<line class="grid-line" x1="${pad.left}" y1="${y.toFixed(1)}" x2="${width - pad.right}" y2="${y.toFixed(1)}"/><text class="axis-label" x="2" y="${(y + 3).toFixed(1)}">${(max - ((max - min) * st) / 4).toFixed(1)}%</text>`;
      }).join('');
      const xAxis = strikes.map((lbl, i) => `<text class="axis-label" x="${(xAt(i) - 20).toFixed(1)}" y="${height - 9}">${lbl}</text>`).join('');

      const drawSmile = (arr, color, dashed = false) => {
        const pts = arr.map((v, i) => (v === null || v === undefined ? null : [xAt(i), yAt(v), v])).filter(Boolean);
        if (!pts.length) return '';
        const d = pathFromPoints(pts);
        const dots = pts.map((p) => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="${dashed ? 2.8 : 4}" fill="${color}" stroke="#0b121d" stroke-width="1.4"/>`).join('');
        return `<path class="chart-line ${dashed ? 'dashed' : ''}" d="${d}" stroke="${color}"/>${dots}`;
      };
      const legend = `
        <text class="axis-label" x="${pad.left}" y="12" fill="var(--gold)">● 1M 微笑曲线</text>
        <text class="axis-label" x="${pad.left + 100}" y="12" fill="var(--teal)">--- 3M 微笑曲线</text>
        <text class="axis-label" x="${pad.left + 205}" y="12" fill="var(--purple)">--- 1Y 微笑曲线</text>
      `;

      wrap.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${width} ${height}">${grid}${legend}${drawSmile(sy, 'var(--purple)', true)}${drawSmile(s3, 'var(--teal)', true)}${drawSmile(s1, 'var(--gold)', false)}${xAxis}</svg>`);

      attachHoverCrosshair(wrap, wrap.querySelector('svg'), tooltip, strikes.length, pad, width, height, (idx) => `
        <div class="tt-date"><span>SGE 波动率微笑 · ${strikes[idx]}</span><span>${sgeLatest?.date || ''}</span></div>
        <div class="tt-row"><span>1M IV</span><strong style="color:var(--gold-soft)">${fmt(s1[idx], 2, '%')}</strong></div>
        <div class="tt-row"><span>3M IV</span><strong style="color:var(--teal)">${fmt(s3[idx], 2, '%')}</strong></div>
        <div class="tt-row"><span>1Y IV</span><strong style="color:var(--purple)">${fmt(sy[idx], 2, '%')}</strong></div>
        <div class="tt-foot">Put > Call 表示市场偏向看跌保护（负偏度）</div>
      `);
    } else {
      // SHFE Option Expiry Curve
      const shfeLatest = ts.shfe_latest;
      const pts = (shfeLatest?.points || []).filter((p) => p.dte > 0 && p.iv > 0);
      if (!pts.length) {
        wrap.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${width} ${height}"><text x="170" y="135" fill="#8495aa" font-size="13">暂无 SHFE 各到期合约波动率曲线</text></svg>`);
        return;
      }
      const ivs = pts.map((p) => p.iv);
      const rawMin = Math.min(...ivs);
      const rawMax = Math.max(...ivs);
      const span = Math.max(rawMax - rawMin, 2);
      const min = Math.floor((rawMin - span * 0.2) * 2) / 2;
      const max = Math.ceil((rawMax + span * 0.2) * 2) / 2;
      const xAt = (i) => pad.left + (i * (width - pad.left - pad.right)) / Math.max(pts.length - 1, 1);
      const yAt = (v) => pad.top + ((max - v) * (height - pad.top - pad.bottom)) / (max - min || 1);

      const grid = [0, 1, 2, 3, 4].map((st) => {
        const y = pad.top + (st * (height - pad.top - pad.bottom)) / 4;
        return `<line class="grid-line" x1="${pad.left}" y1="${y.toFixed(1)}" x2="${width - pad.right}" y2="${y.toFixed(1)}"/><text class="axis-label" x="2" y="${(y + 3).toFixed(1)}">${(max - ((max - min) * st) / 4).toFixed(1)}%</text>`;
      }).join('');
      const xAxis = pts.map((p, i) => `<text class="axis-label" x="${(xAt(i) - 22).toFixed(1)}" y="${height - 9}">${p.contract.toUpperCase()} (${p.dte}d)</text>`).join('');
      const coords = pts.map((p, i) => [xAt(i), yAt(p.iv), p]);
      const d = pathFromPoints(coords);
      const dots = coords.map((c, idx) => {
        const anchor = idx === 0 ? 'start' : idx === coords.length - 1 ? 'end' : 'middle';
        const dx = idx === 0 ? 4 : idx === coords.length - 1 ? -4 : 0;
        return `<circle cx="${c[0].toFixed(1)}" cy="${c[1].toFixed(1)}" r="4.5" fill="var(--gold)" stroke="#0b121d" stroke-width="1.5"/><text class="axis-label" text-anchor="${anchor}" x="${(c[0] + dx).toFixed(1)}" y="${(c[1] - 9).toFixed(1)}" fill="var(--gold-soft)">${c[2].iv.toFixed(2)}%</text>`;
      }).join('');
      const legend = `<text class="axis-label" x="${pad.left}" y="12" fill="var(--gold-soft)">● SHFE 黄金期权官方 Sigma (${shfeLatest.date})</text>`;

      wrap.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${width} ${height}">${grid}${legend}<path class="chart-line" d="${d}" stroke="var(--gold)"/>${dots}${xAxis}</svg>`);

      attachHoverCrosshair(wrap, wrap.querySelector('svg'), tooltip, pts.length, pad, width, height, (idx) => {
        const p = pts[idx];
        return `
          <div class="tt-date"><span>SHFE ${p.contract.toUpperCase()}</span><span>${p.dte} 天到期</span></div>
          <div class="tt-row"><span>官方隐含波动率</span><strong style="color:var(--gold-soft)">${fmt(p.iv, 2, '%')}</strong></div>
          <div class="tt-row"><span>预计期权到期日</span><strong>${p.expiry_est}</strong></div>
          <div class="tt-row"><span>成交量 / 持仓量</span><strong>${(p.volume ?? 0).toLocaleString()} / ${(p.open_interest ?? 0).toLocaleString()}</strong></div>
        `;
      });
    }
  };

  /* ---------------- Module 4: Signal History & Forward Returns ---------------- */
  const computeLocalSignalStats = () => {
    if (state.payload?.signal_stats && state.mode === 'live') return state.payload.signal_stats;
    const rows = state.rows;
    const episodes = { 'Watch buy': [], 'Risk alert': [], Reduce: [] };
    const totals = { 'Watch buy': 0, 'Risk alert': 0, Reduce: 0 };
    const lastIdx = {};
    rows.forEach((r, i) => {
      if (totals[r.signal] !== undefined) totals[r.signal] += 1;
      if (episodes[r.signal]) {
        const prevSig = i > 0 ? rows[i - 1].signal : null;
        if (prevSig !== r.signal || (i - (lastIdx[r.signal] ?? -999)) >= 10) {
          episodes[r.signal].push(r);
          lastIdx[r.signal] = i;
        }
      }
    });
    const out = {};
    Object.keys(episodes).forEach((sig) => {
      const evs = episodes[sig];
      const r20 = evs.map((e) => e.fwd_ret_20d).filter((v) => v !== null);
      const r60 = evs.map((e) => e.fwd_ret_60d).filter((v) => v !== null);
      out[sig] = {
        total_days: totals[sig],
        episode_count: evs.length,
        avg_fwd_20d: r20.length ? Number((r20.reduce((a, b) => a + b, 0) / r20.length).toFixed(2)) : null,
        avg_fwd_60d: r60.length ? Number((r60.reduce((a, b) => a + b, 0) / r60.length).toFixed(2)) : null,
        win_rate_20d: r20.length ? Number(((r20.filter((x) => x > 0).length / r20.length) * 100).toFixed(1)) : null,
        win_rate_60d: r60.length ? Number(((r60.filter((x) => x > 0).length / r60.length) * 100).toFixed(1)) : null,
        recent_5: [...evs.slice(-5)].reverse(),
      };
    });
    return out;
  };

  const renderSignalHistory = () => {
    const stats = computeLocalSignalStats();
    const types = ['Watch buy', 'Risk alert', 'Reduce'];
    $('#signal-stats-grid').innerHTML = types.map((sig) => {
      const s = stats[sig] || {};
      const tone = signalTone(sig);
      return `
        <div class="stat-mini">
          <div class="stat-mini-head">
            <span class="pill ${tone}">${sig}</span>
            <span style="color:var(--muted);font-size:11px">${s.episode_count ?? 0} 次波段 / ${s.total_days ?? 0} 日</span>
          </div>
          <div class="stat-mini-grid">
            <div><span>后续 20D 均收益</span><strong class="${deltaClass(s.avg_fwd_20d)}">${fmtSigned(s.avg_fwd_20d, 2, '%')}</strong></div>
            <div><span>后续 60D 均收益</span><strong class="${deltaClass(s.avg_fwd_60d)}">${fmtSigned(s.avg_fwd_60d, 2, '%')}</strong></div>
            <div><span>20D 正收益胜率</span><strong>${fmt(s.win_rate_20d, 1, '%')}</strong></div>
            <div><span>60D 正收益胜率</span><strong>${fmt(s.win_rate_60d, 1, '%')}</strong></div>
          </div>
        </div>
      `;
    }).join('');

    const curStats = stats[state.episodeTab] || { recent_5: [] };
    $('#recent-episodes-title').textContent = `最近 5 次「${state.episodeTab}」独立信号表现`;
    const list = curStats.recent_5 || [];
    if (!list.length) {
      $('#recent-episodes-list').innerHTML = `<div class="episode-item"><span>—</span><span style="color:var(--muted)">当前历史窗口内尚未出现「${esc(state.episodeTab)}」信号。</span><span>—</span></div>`;
      return;
    }
    $('#recent-episodes-list').innerHTML = list.map((ev) => `
      <div class="episode-item">
        <strong class="num">${ev.date}</strong>
        <div>
          <span class="pill ${signalTone(state.episodeTab)}">${state.episodeTab}</span>
          <span style="margin-left:8px;color:var(--text-soft)">SHFE IV ${fmt(ev.shfe_iv, 2, '%')} · 分位 ${fmt(ev.iv_percentile, 1, '%')} · 参考价 ${fmt(ev.spot, 2)}</span>
          <div style="color:var(--muted);font-size:10.5px;margin-top:3px">${esc(ev.signal_reason)}</div>
        </div>
        <div class="episode-returns num">
          <span>20D <strong class="${deltaClass(ev.fwd_ret_20d)}">${ev.fwd_ret_20d === null ? '待验证' : fmtSigned(ev.fwd_ret_20d, 2, '%')}</strong></span>
          <span>60D <strong class="${deltaClass(ev.fwd_ret_60d)}">${ev.fwd_ret_60d === null ? '待验证' : fmtSigned(ev.fwd_ret_60d, 2, '%')}</strong></span>
        </div>
      </div>
    `).join('');
  };

  /* ---------------- Module 5: Data Quality & Filterable Table ---------------- */
  const renderQualityCards = () => {
    const rows = state.rows;
    const q = state.mode === 'live' && state.payload?.quality ? state.payload.quality : {
      shfe_days: rows.filter((r) => r.shfe_iv !== null).length,
      sge_days: rows.filter((r) => r.sge_iv !== null).length,
      market_date_diff: Math.abs(rows.filter((r) => r.shfe_iv !== null).length - rows.filter((r) => r.sge_iv !== null).length),
      missing_iv_count: rows.filter((r) => r.shfe_iv === null || r.sge_iv === null).length,
      duplicate_count: 0,
      anomaly_jump_count: rows.filter((r) => r.quality_status === '异常跳变').length,
      date_gap_count: rows.filter((r) => String(r.anomaly_flags).includes('date_gap')).length,
      validation_status: rows.some((r) => r.quality_status !== '正常') ? '存在提示项' : '通过',
    };

    const qPill = $('#quality-status-pill');
    qPill.textContent = `校验：${q.validation_status}`;
    qPill.className = `pill ${q.validation_status === '通过' ? 'green' : 'gold'}`;

    const cards = [
      ['SHFE 有效交易日', `${q.shfe_days} 天`, ''],
      ['SGE 有效交易日', `${q.sge_days} 天`, ''],
      ['两市场日期差', `${q.market_date_diff} 天`, q.market_date_diff > 0 ? 'neutral' : 'positive'],
      ['缺失 IV 记录数', `${q.missing_iv_count} 条`, q.missing_iv_count > 0 ? 'negative' : 'positive'],
      ['重复日期数', `${q.duplicate_count} 条`, q.duplicate_count > 0 ? 'negative' : 'positive'],
      ['异常跳变标记', `${q.anomaly_jump_count} 条`, q.anomaly_jump_count > 0 ? 'negative' : 'positive'],
      ['超长日期缺口 (>11天)', `${q.date_gap_count} 处`, q.date_gap_count > 0 ? 'neutral' : 'positive'],
      ['覆盖时间跨度', rows.length ? `${rows[0].date.slice(2)} ~ ${rows[rows.length - 1].date.slice(2)}` : '—', ''],
    ];

    $('#quality-grid').innerHTML = cards.map(([lbl, val, cls]) => `
      <div class="q-card"><span>${lbl}</span><strong class="num ${cls}">${val}</strong></div>
    `).join('');
  };

  const getFilteredRows = () => {
    const f = state.filters;
    return state.rows.filter((r) => {
      if (f.start && r.date < f.start) return false;
      if (f.end && r.date > f.end) return false;
      if (f.venue === 'BOTH' && (r.shfe_iv === null || r.sge_iv === null)) return false;
      if (f.venue === 'MISSING_SGE' && r.sge_iv !== null) return false;
      if (f.signal !== 'ALL' && r.signal !== f.signal) return false;
      if (f.anomalyOnly && r.quality_status !== '异常跳变') return false;
      if (f.missingOnly && r.shfe_iv !== null && r.sge_iv !== null && !r.missing_fields) return false;
      return true;
    });
  };

  const renderTable = () => {
    const filtered = getFilteredRows();
    const reversed = [...filtered].reverse();
    const shown = reversed.slice(0, state.tableLimit);

    $('#data-status').textContent = `总计 ${state.rows.length} 条记录 · 当前筛选命中 ${filtered.length} 条 · 点击任意行展开详情`;
    $('#table-count-label').textContent = `显示最新 ${shown.length} / ${filtered.length} 条筛选结果`;
    const moreBtn = $('#table-more-btn');
    moreBtn.style.display = shown.length < filtered.length ? 'inline-flex' : 'none';

    if (!shown.length) {
      $('#data-table').innerHTML = `<tr><td colspan="10" style="text-align:center;color:var(--muted);padding:26px">当前筛选条件下无匹配观测记录</td></tr>`;
      return;
    }

    $('#data-table').innerHTML = shown.map((r) => {
      const expanded = state.expandedDate === r.date;
      const qTone = r.quality_status === '正常' ? 'green' : r.quality_status === '异常跳变' ? 'red' : 'gold';
      const fwdHtml = `<span class="${deltaClass(r.fwd_ret_20d)}">${r.fwd_ret_20d === null ? '—' : fmtSigned(r.fwd_ret_20d, 1, '%')}</span> / <span class="${deltaClass(r.fwd_ret_60d)}">${r.fwd_ret_60d === null ? '—' : fmtSigned(r.fwd_ret_60d, 1, '%')}</span>`;
      let html = `
        <tr class="data-row ${expanded ? 'expanded' : ''}" data-date="${r.date}" tabindex="0" aria-expanded="${expanded}">
          <td><strong>${r.date}</strong></td>
          <td>${fmt(r.spot, 2)}</td>
          <td>${fmt(r.shfe_iv, 2, '%')}</td>
          <td>${r.sge_iv === null ? '<span class="negative">缺失</span>' : fmt(r.sge_iv, 2, '%')}</td>
          <td>${fmtSigned(r.cross_spread, 2, 'pp')}</td>
          <td>${fmt(r.hv20, 2, '%')}</td>
          <td>${fmt(r.iv_percentile, 1, '%')}</td>
          <td><span class="pill ${signalTone(r.signal)}">${esc(r.signal)}</span></td>
          <td>${fwdHtml}</td>
          <td><span class="pill ${qTone}">${esc(r.quality_status)}</span></td>
        </tr>
      `;
      if (expanded) {
        html += `
          <tr class="detail-row"><td colspan="10">
            <div class="detail-grid">
              <div class="detail-item"><span>SHFE 主力合约 &amp; 日涨跌</span><strong>${esc(r.spot_contract.toUpperCase() || '—')} · ${fmtSigned(r.spot_change_1d_pct, 2, '%')}</strong></div>
              <div class="detail-item"><span>均线参考 (MA20 / MA60)</span><strong>${fmt(r.ma20, 2)} / ${fmt(r.ma60, 2)}</strong></div>
              <div class="detail-item"><span>SHFE IV 变化 (1D / 5D / 20D)</span><strong>${fmtSigned(r.shfe_iv_change_1d, 2)} / ${fmtSigned(r.shfe_iv_change_5d, 2)} / ${fmtSigned(r.shfe_iv_change_20d, 2)} pp</strong></div>
              <div class="detail-item"><span>SGE 1M IV 变化 (1D / 5D / 20D)</span><strong>${fmtSigned(r.sge_iv_change_1d, 2)} / ${fmtSigned(r.sge_iv_change_5d, 2)} / ${fmtSigned(r.sge_iv_change_20d, 2)} pp</strong></div>
              <div class="detail-item"><span>SGE 多期限 ATMF (1W / 3M / 6M / 1Y)</span><strong>${fmt(r.sge_1w, 2)}% / ${fmt(r.sge_3m, 2)}% / ${fmt(r.sge_6m, 2)}% / ${fmt(r.sge_1y, 2)}%</strong></div>
              <div class="detail-item"><span>期限形态 &amp; 1M 偏度 (RR25 / BF25)</span><strong>${esc(r.term_regime || '—')} · ${fmtSigned(r.sge_1m_rr25, 2)} / ${fmtSigned(r.sge_1m_bf25, 2)}</strong></div>
              <div class="detail-item"><span>数据来源</span><strong>${esc(r.data_source)}</strong></div>
              <div class="detail-item"><span>异常标记 / 缺失字段</span><strong>${esc(r.anomaly_flags || '无')} / ${esc(r.missing_fields || '无')}</strong></div>
            </div>
            <div class="detail-reason"><strong>信号触发原因（强度：${esc(r.signal_strength)}）：</strong>${esc(r.signal_reason)}</div>
          </td></tr>
        `;
      }
      return html;
    }).join('');
  };

  /* ---------------- Module 6: Run History Center ---------------- */
  const renderRunHistory = () => {
    const runs = state.payload?.run_history || [];
    const tbody = $('#run-history-table');
    if (!runs.length) {
      tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:22px">暂无运行历史记录</td></tr>`;
      return;
    }
    tbody.innerHTML = runs.map((run) => {
      const tone = run.status === 'success' || run.status === 'market_closed' ? 'green' : run.status === 'warning' ? 'gold' : 'red';
      const label = run.status === 'success' ? '成功' : run.status === 'market_closed' ? '休市' : run.status === 'warning' ? '成功（含提示）' : '失败';
      const note = run.error || run.market_status?.note || (run.warnings && run.warnings.length ? run.warnings[0] : '全部校验通过');
      const link = run.run_url ? `<a href="${esc(run.run_url)}" target="_blank" rel="noopener noreferrer" style="color:var(--gold-soft);margin-left:8px">Actions 日志 ↗</a>` : '';
      return `
        <tr>
          <td>${fmtDateTime(run.run_at)}</td>
          <td><span class="pill ${tone}">${label}</span></td>
          <td>${run.fetched_rows ?? '—'} / +${run.added_rows ?? 0}</td>
          <td>${run.total_rows ?? '—'}</td>
          <td>${run.missing_iv_count ?? 0} / ${run.anomaly_count ?? 0}</td>
          <td><span class="pill ${signalTone(run.latest_signal)}">${esc(run.latest_signal || '—')}</span></td>
          <td>${run.duration_s != null ? `${run.duration_s}s` : '—'}</td>
          <td style="white-space:normal;max-width:340px;color:var(--text-soft)">${esc(note)}${link}</td>
        </tr>
      `;
    }).join('');
  };

  /* ---------------- CSV Export Helper ---------------- */
  const exportCsv = (rows, filename) => {
    const cols = ['date', 'spot', 'spot_contract', 'shfe_iv', 'sge_iv', 'sge_1w', 'sge_3m', 'sge_6m', 'sge_1y', 'sge_1m_rr25', 'sge_1m_bf25', 'ma20', 'ma60', 'hv20', 'iv_percentile', 'iv_rank', 'cross_spread', 'term_regime', 'signal', 'fwd_ret_20d', 'fwd_ret_60d', 'data_source', 'quality_status'];
    const lines = [
      cols.join(','),
      ...rows.map((r) => cols.map((c) => {
        const v = r[c];
        if (v === null || v === undefined) return '';
        const s = String(v);
        return s.includes(',') ? `"${s.replace(/"/g, '""')}"` : s;
      }).join(',')),
    ];
    const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
    showToast(`已导出 ${rows.length} 条记录至 ${filename}`);
  };

  /* ---------------- Master Render ---------------- */
  const renderAll = () => {
    renderHealth();
    renderKpis();
    renderDecisionCard();
    renderVolChart();
    renderPriceChart();
    renderTermStructure();
    renderSignalHistory();
    renderQualityCards();
    renderTable();
    renderRunHistory();
  };

  /* ---------------- Data Loading ---------------- */
  const loadLivePayload = async () => {
    try {
      const resp = await fetch('../data/latest.json', { cache: 'no-store' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = await resp.json();
      const rows = (payload.rows || []).map(normalizeRow).filter((r) => r.date && r.spot !== null);
      if (!rows.length) throw new Error('latest.json 中没有有效观测行');
      state.mode = 'live';
      state.payload = payload;
      state.rows = rows;
      const lastDate = rows[rows.length - 1].date;
      if (!state.filters.start) state.filters.start = rows[0].date;
      if (!state.filters.end) state.filters.end = lastDate;
      $('#filter-start').value = state.filters.start;
      $('#filter-end').value = state.filters.end;
      // Default episode tab to current active non-Neutral signal if applicable
      const curSig = rows[rows.length - 1].signal;
      if (['Watch buy', 'Risk alert', 'Reduce'].includes(curSig)) {
        state.episodeTab = curSig;
        $$('#episode-type-tabs button').forEach((b) => b.classList.toggle('active', b.dataset.sig === curSig));
      }
      renderAll();
    } catch (err) {
      console.warn('Failed to load ../data/latest.json, falling back to embedded sample.', err);
      state.mode = 'sample';
      state.payload = null;
      state.rows = enrichImportedRows(FALLBACK_SAMPLE.map(normalizeRow));
      renderAll();
    }
  };

  const restoreSavedImportOrLoadLive = async () => {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved) {
      try {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed) && parsed.length) {
          state.mode = 'imported';
          state.rows = enrichImportedRows(parsed.map(normalizeRow));
          renderAll();
          return;
        }
      } catch (_) {
        localStorage.removeItem(STORAGE_KEY);
      }
    }
    await loadLivePayload();
  };

  /* ---------------- Event Bindings ---------------- */
  const bindEvents = () => {
    // Sidebar navigation
    $$('.nav button').forEach((btn) => {
      btn.addEventListener('click', () => {
        $$('.nav button').forEach((b) => { b.classList.remove('active'); b.removeAttribute('aria-current'); });
        btn.classList.add('active');
        btn.setAttribute('aria-current', 'page');
        const map = {
          overview: '#overview-section',
          volatility: '#volatility-section',
          term: '#term-section',
          signals: '#signals-section',
          quality: '#quality-section',
          runs: '#runs-section',
        };
        const target = $(map[btn.dataset.section] || '#overview-section');
        if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    });

    // Range buttons
    $$('#vol-ranges button').forEach((btn) => {
      btn.addEventListener('click', () => {
        $$('#vol-ranges button').forEach((b) => { b.classList.remove('active'); b.setAttribute('aria-pressed', 'false'); });
        btn.classList.add('active');
        btn.setAttribute('aria-pressed', 'true');
        state.range = btn.dataset.range;
        renderVolChart();
        renderPriceChart();
      });
    });

    // Volatility series toggles
    $$('#vol-series-toggles button').forEach((btn) => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.series;
        state.volSeries[key] = !state.volSeries[key];
        btn.classList.toggle('off', !state.volSeries[key]);
        btn.setAttribute('aria-pressed', String(state.volSeries[key]));
        renderVolChart();
      });
    });

    // Price series toggles
    $$('#price-series-toggles button').forEach((btn) => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.series;
        state.priceSeries[key] = !state.priceSeries[key];
        btn.classList.toggle('off', !state.priceSeries[key]);
        btn.setAttribute('aria-pressed', String(state.priceSeries[key]));
        renderPriceChart();
      });
    });

    // Term structure tabs
    $$('#ts-tabs button').forEach((btn) => {
      btn.addEventListener('click', () => {
        $$('#ts-tabs button').forEach((b) => { b.classList.remove('active'); b.setAttribute('aria-selected', 'false'); });
        btn.classList.add('active');
        btn.setAttribute('aria-selected', 'true');
        state.tsTab = btn.dataset.ts;
        renderTermStructure();
      });
    });

    // Episode tabs
    $$('#episode-type-tabs button').forEach((btn) => {
      btn.addEventListener('click', () => {
        $$('#episode-type-tabs button').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        state.episodeTab = btn.dataset.sig;
        renderSignalHistory();
      });
    });

    // Table filters
    const syncFilters = () => {
      state.filters.start = $('#filter-start').value;
      state.filters.end = $('#filter-end').value;
      state.filters.venue = $('#filter-venue').value;
      state.filters.signal = $('#filter-signal').value;
      state.filters.anomalyOnly = $('#filter-anomaly').checked;
      state.filters.missingOnly = $('#filter-missing').checked;
      state.tableLimit = 30;
      renderTable();
    };
    ['#filter-start', '#filter-end', '#filter-venue', '#filter-signal', '#filter-anomaly', '#filter-missing'].forEach((s) => {
      $(s).addEventListener('change', syncFilters);
    });

    $('#filter-reset-btn').addEventListener('click', () => {
      state.filters = { start: state.rows[0]?.date || '', end: state.rows[state.rows.length - 1]?.date || '', venue: 'ALL', signal: 'ALL', anomalyOnly: false, missingOnly: false };
      $('#filter-start').value = state.filters.start;
      $('#filter-end').value = state.filters.end;
      $('#filter-venue').value = 'ALL';
      $('#filter-signal').value = 'ALL';
      $('#filter-anomaly').checked = false;
      $('#filter-missing').checked = false;
      state.tableLimit = 30;
      renderTable();
    });

    $('#table-more-btn').addEventListener('click', () => {
      state.tableLimit += 50;
      renderTable();
    });

    // Expandable row click / keyboard
    $('#data-table').addEventListener('click', (e) => {
      const tr = e.target.closest('tr.data-row');
      if (!tr) return;
      state.expandedDate = state.expandedDate === tr.dataset.date ? null : tr.dataset.date;
      renderTable();
    });
    $('#data-table').addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      const tr = e.target.closest('tr.data-row');
      if (!tr) return;
      e.preventDefault();
      state.expandedDate = state.expandedDate === tr.dataset.date ? null : tr.dataset.date;
      renderTable();
    });

    // Exports
    $('#export-all-btn').addEventListener('click', () => exportCsv(state.rows, 'gold_iv_full_snapshot.csv'));
    $('#export-vol-csv').addEventListener('click', () => exportCsv(getRangeRows(), `gold_iv_${state.range}.csv`));
    $('#export-filtered-btn').addEventListener('click', () => exportCsv(getFilteredRows(), 'gold_iv_filtered.csv'));
    $('#export-vol-png').addEventListener('click', () => exportSvgToPng('#vol-chart-wrap', `gold_iv_${state.range}.png`));
    $('#export-price-png').addEventListener('click', () => exportSvgToPng('#price-chart-wrap', `gold_price_${state.range}.png`));

    // Restore live data from imported snapshot
    const resetToLive = async () => {
      localStorage.removeItem(STORAGE_KEY);
      state.expandedDate = null;
      await loadLivePayload();
      showToast('已恢复线上官方实盘数据');
    };
    $('#reset-live-btn').addEventListener('click', resetToLive);
    $('#alert-action-btn').addEventListener('click', resetToLive);

    // CSV import
    $('#csv-input').addEventListener('change', async (evt) => {
      const file = evt.target.files?.[0];
      if (!file) return;
      try {
        const text = await file.text();
        const lines = text.replace(/^\uFEFF/, '').trim().split(/\r?\n/).filter(Boolean);
        if (lines.length < 2) return showToast('CSV 至少需要表头和一行数据');
        const headers = lines.shift().split(',').map((h) => h.trim().toLowerCase());
        const parsed = lines.map((line) => {
          const vals = line.split(',').map((v) => v.trim());
          const obj = Object.fromEntries(headers.map((h, i) => [h, vals[i]]));
          return normalizeRow(obj);
        }).filter((r) => r.date && r.spot !== null);
        if (!parsed.length) return showToast('未识别到有效行，请检查 date/spot 列');
        state.mode = 'imported';
        state.rows = enrichImportedRows(parsed);
        localStorage.setItem(STORAGE_KEY, JSON.stringify(state.rows));
        state.filters.start = state.rows[0].date;
        state.filters.end = state.rows[state.rows.length - 1].date;
        $('#filter-start').value = state.filters.start;
        $('#filter-end').value = state.filters.end;
        renderAll();
        showToast(`已导入 ${state.rows.length} 条记录（${file.name}）`);
      } catch (err) {
        showToast(`CSV 解析失败：${err.message}`);
      } finally {
        evt.target.value = '';
      }
    });
  };

  bindEvents();
  restoreSavedImportOrLoadLive();
})();
