const state = {
  records: [],
  filtered: [],
  debts: [],
  decisionRules: null,
  integrityReport: null,
  budgetTargets: null,
  charts: {
    monthly: null,
    category: null,
    runrate: null,
    method: null,
    forecast: null,
    quadrant: null,
    sparkIncome: null,
    sparkExpense: null,
    sparkNet: null,
    sparkSaving: null,
    sparkBurn: null,
    sparkVolatility: null,
  },
};

const monthNames = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic'];
const moneyFmt = new Intl.NumberFormat('es-MX', { style: 'currency', currency: 'MXN', maximumFractionDigits: 2 });
const pctFmt = new Intl.NumberFormat('es-MX', { style: 'percent', maximumFractionDigits: 1 });
const PRIVACY_KEY = 'finance_dashboard_privacy_mode';
const BUDGET_OVERRIDES_KEY = 'finance_budget_targets';

const C = {
  amber: '#0071e3',
  green: '#30d158',
  red: '#ff453a',
  cyan: '#64d2ff',
  muted: '#86868b',
  text: '#f5f5f7',
  panel: '#272729',
  grid: 'rgba(245,245,247,0.14)',
};

const DEFAULT_DECISION_RULES = {
  decision_engine: {
    max_actions: 5,
    thresholds: {
      saving_rate_low: 0.1,
      category_share_high: 0.28,
      due_soon_days: 14,
      debt_to_income_high: 1.2,
      recent_net_negative: 0,
    },
    weights: {
      due_soon: 100,
      saving_low: 80,
      category_concentration: 60,
      debt_pressure: 70,
      net_negative: 50,
      debt_summary: 30,
    },
  },
  leaks: {
    top_n: 5,
    default_cut_rate: 0.1,
    cut_by_category: {
      'Restaurantes / Delivery': 0.15,
      'Suscripciones (Netflix, Spotify...)': 0.2,
      'Gastos imprevistos': 0.1,
      'Ropa / Calzado': 0.12,
      'Viajes / Vacaciones': 0.12,
      'Supermercado': 0.07,
      'Gasolina / Transporte': 0.07,
      'Deudas / Créditos': 0.0,
    },
  },
};

function mergeRules(base, incoming) {
  const out = { ...base };
  if (!incoming || typeof incoming !== 'object') return out;

  Object.keys(incoming).forEach((k) => {
    const bv = out[k];
    const iv = incoming[k];
    if (Array.isArray(iv)) out[k] = [...iv];
    else if (iv && typeof iv === 'object' && bv && typeof bv === 'object') out[k] = mergeRules(bv, iv);
    else out[k] = iv;
  });

  return out;
}

function rules() {
  return state.decisionRules || DEFAULT_DECISION_RULES;
}

function formatCount(n) {
  return new Intl.NumberFormat('es-MX').format(Number(n || 0));
}

function integrityEntries(report) {
  if (!report?.counts) return [];
  const counts = report.counts;
  const samples = report.samples || {};
  return [
    {
      key: 'invalid_categories',
      title: 'Categorías fuera del catálogo',
      count: Number(counts.invalid_categories || 0),
      desc: 'Transacciones clasificadas con categorías que no existen en los catálogos canónicos.',
      sample: samples.invalid_categories?.[0]
        ? `Fila ${samples.invalid_categories[0].row}: ${samples.invalid_categories[0].type} / ${samples.invalid_categories[0].category}`
        : '',
    },
    {
      key: 'strict_cfo_duplicates',
      title: 'Duplicados CFO',
      count: Number(counts.strict_cfo_duplicates || 0),
      desc: 'Movimientos repetidos en fecha, descripción, tipo y monto; riesgo directo de doble contabilización.',
      sample: samples.strict_cfo_duplicate_groups?.[0]
        ? `${samples.strict_cfo_duplicate_groups[0][0]} -> filas ${samples.strict_cfo_duplicate_groups[0][1].join(', ')}`
        : '',
    },
    {
      key: 'strict_duplicates',
      title: 'Duplicados exactos',
      count: Number(counts.strict_duplicates || 0),
      desc: 'Duplicados incluyendo método de pago; suelen ser el caso más claro para depuración.',
      sample: '',
    },
    {
      key: 'semantic_duplicates',
      title: 'Duplicados semánticos',
      count: Number(counts.semantic_duplicates || 0),
      desc: 'Posibles duplicados por fecha, descripción y monto aun cuando cambió la clasificación.',
      sample: '',
    },
    {
      key: 'negative_amount',
      title: 'Montos negativos',
      count: Number(counts.negative_amount || 0),
      desc: 'Ajustes o pagos negativos que merecen revisión para confirmar signo y tipo de flujo.',
      sample: samples.negative_amount_issues?.[0]
        ? `Fila ${samples.negative_amount_issues[0].row}: ${samples.negative_amount_issues[0].category} ${moneyFmt.format(samples.negative_amount_issues[0].amount)}`
        : '',
    },
    {
      key: 'gastos_imprevistos_concentration_warnings',
      title: 'Concentración en gastos imprevistos',
      count: Number(counts.gastos_imprevistos_concentration_warnings || 0),
      desc: 'La categoría de imprevistos está absorbiendo demasiado gasto operativo para seguir siendo útil.',
      sample: samples.gastos_imprevistos_concentration?.[0]
        ? `${pctFmt.format(samples.gastos_imprevistos_concentration[0].share)} del gasto operativo vs umbral ${pctFmt.format(samples.gastos_imprevistos_concentration[0].threshold)}`
        : '',
    },
  ];
}

function integritySeverity(report) {
  const rows = integrityEntries(report);
  const weighted = rows.reduce((acc, row) => {
    const weight = row.key === 'strict_cfo_duplicates' || row.key === 'invalid_categories' ? 3 : 1;
    return acc + row.count * weight;
  }, 0);
  if (!report?.counts) return { tone: 'warn', label: 'SIN REPORTE', weighted: 0 };
  if (weighted >= 12) return { tone: 'critical', label: 'CRITICO', weighted };
  if (weighted > 0) return { tone: 'warn', label: 'ADVERTENCIAS', weighted };
  return { tone: 'ok', label: 'OK', weighted };
}

function renderIntegrityStatus() {
  const report = state.integrityReport;
  const severity = integritySeverity(report);
  els.integrityBadge.className = `integrity-badge ${severity.tone}`;
  els.integrityBadge.textContent = severity.label;

  if (!report?.counts) {
    els.integritySummary.textContent = 'No se pudo cargar el reporte de integridad.';
    els.integrityWarnings.innerHTML = '';
    return;
  }

  const issues = integrityEntries(report).filter((item) => item.count > 0);
  const auditedAt = report.audited_at || 'n/a';
  const datasetRows = formatCount(report.rows_with_data || 0);
  els.integritySummary.innerHTML = severity.tone === 'ok'
    ? `Auditoría al <strong>${auditedAt}</strong> sobre <strong>${datasetRows}</strong> filas. Sin hallazgos activos.`
    : `Auditoría al <strong>${auditedAt}</strong> sobre <strong>${datasetRows}</strong> filas. Se detectaron <strong>${formatCount(issues.length)}</strong> frentes de riesgo que requieren depuración antes de confiar en el tablero como fuente contable.`;

  els.integrityWarnings.innerHTML = issues.length
    ? issues.map((item) => `
      <article class="integrity-warning">
        <div class="integrity-warning-head">
          <div class="integrity-warning-title">${item.title}</div>
          <div class="integrity-warning-count">${formatCount(item.count)}</div>
        </div>
        <div class="integrity-warning-desc">${item.desc}</div>
        ${item.sample ? `<div class="integrity-warning-sample">${item.sample}</div>` : ''}
      </article>
    `).join('')
    : '<article class="integrity-warning"><div class="integrity-warning-title">Sin advertencias</div><div class="integrity-warning-desc">El último barrido no encontró faltantes, duplicados ni clasificaciones fuera de catálogo.</div></article>';
}

function hexToRgba(color, alpha = 1) {
  if (!color || typeof color !== 'string') return `rgba(255,255,255,${alpha})`;
  const value = color.trim();

  if (value.startsWith('rgba(') || value.startsWith('rgb(')) {
    const nums = value.match(/[\d.]+/g);
    if (!nums || nums.length < 3) return `rgba(255,255,255,${alpha})`;
    return `rgba(${nums[0]}, ${nums[1]}, ${nums[2]}, ${alpha})`;
  }

  const clean = value.replace('#', '');
  if (clean.length !== 6) return `rgba(255,255,255,${alpha})`;
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function chartPlugins(legendPosition = 'top') {
  return {
    legend: {
      position: legendPosition,
      labels: {
        color: C.muted,
        usePointStyle: true,
        boxWidth: 8,
        boxHeight: 8,
      },
    },
    tooltip: {
      backgroundColor: hexToRgba(C.panel, 0.95),
      borderColor: hexToRgba(C.grid, 0.35),
      borderWidth: 1,
      titleColor: C.text,
      bodyColor: C.text,
      displayColors: true,
    },
  };
}

function refreshThemeColors() {
  const s = getComputedStyle(document.documentElement);
  C.amber = s.getPropertyValue('--amber').trim() || C.amber;
  C.green = s.getPropertyValue('--green').trim() || C.green;
  C.red = s.getPropertyValue('--red').trim() || C.red;
  C.cyan = s.getPropertyValue('--cyan').trim() || C.cyan;
  C.muted = s.getPropertyValue('--muted').trim() || C.muted;
  C.text = s.getPropertyValue('--text').trim() || C.text;
  C.panel = s.getPropertyValue('--panel').trim() || C.panel;
  C.grid = s.getPropertyValue('--chart-grid').trim() || C.grid;
}

function applyChartDefaults() {
  Chart.defaults.color = C.muted;
  Chart.defaults.font.family = "-apple-system,BlinkMacSystemFont,'SF Pro Text','SF Pro Display','Helvetica Neue',sans-serif";
  Chart.defaults.borderColor = hexToRgba(C.grid, 0.6);
}

const els = {
  sourceMeta: document.getElementById('source-meta'),
  ticker: document.getElementById('ticker-line'),
  privacyBtn: document.getElementById('privacy-btn'),
  privacyIcon: document.getElementById('privacy-icon'),
  privacyLabel: document.getElementById('privacy-label'),
  reloadBtn: document.getElementById('reload-btn'),

  year: document.getElementById('year-filter'),
  month: document.getElementById('month-filter'),
  type: document.getElementById('type-filter'),
  category: document.getElementById('category-filter'),
  method: document.getElementById('method-filter'),
  search: document.getElementById('search-filter'),

  kIncome: document.getElementById('kpi-income'),
  kExpense: document.getElementById('kpi-expense'),
  kNet: document.getElementById('kpi-net'),
  kSaving: document.getElementById('kpi-saving-rate'),
  kBurn: document.getElementById('kpi-burn'),
  kVol: document.getElementById('kpi-volatility'),

  sparkIncome: document.getElementById('spark-income'),
  sparkExpense: document.getElementById('spark-expense'),
  sparkNet: document.getElementById('spark-net'),
  sparkSaving: document.getElementById('spark-saving'),
  sparkBurn: document.getElementById('spark-burn'),
  sparkVolatility: document.getElementById('spark-volatility'),

  leaks: document.getElementById('top-leaks'),
  decisionActions: document.getElementById('decision-actions'),
  activeDebts: document.getElementById('active-debts'),
  activeDebtCount: document.getElementById('active-debt-count'),
  riskCockpit: document.getElementById('risk-cockpit'),
  boardSummary: document.getElementById('board-summary'),
  pnlBody: document.getElementById('pnl-body'),
  cfoInsights: document.getElementById('cfo-insights'),
  anomalyBody: document.getElementById('anomaly-body'),
  txBody: document.getElementById('tx-body'),
  tableCount: document.getElementById('table-count'),
  integrityBadge: document.getElementById('integrity-badge'),
  integritySummary: document.getElementById('integrity-summary'),
  integrityWarnings: document.getElementById('integrity-warnings'),

  budgetVsActual: document.getElementById('budget-vs-actual'),
  budgetEditor: document.getElementById('budget-editor'),

  kSavingTargetBadge: document.getElementById('kpi-saving-target-badge'),
  kSavingTrend: document.getElementById('kpi-saving-trend'),

  syncBadge: document.getElementById('finanzas-status'),
};

function parseDate(v) {
  const d = new Date(`${v}T00:00:00`);
  return Number.isNaN(d.getTime()) ? null : d;
}

const INVESTMENT_TYPES = new Set(['inversión', 'retiro inversión', 'venta inversión']);
const INVESTMENT_CATEGORIES = new Set(['ahorro / inversión', 'inversiones']);
const OPERATIONAL_EXPENSE_EXCLUDED_CATEGORIES = new Set([
  'ahorro / inversión',
  'deudas / créditos',
  'inversiones',
  'transferencia',
]);

function normalizeLower(v) {
  return (v || '').toString().trim().toLowerCase();
}

function isInvestmentRecord(r) {
  const tipo = normalizeLower(r?.tipo);
  const flujo = normalizeLower(r?.tipo_flujo);
  const categoria = normalizeLower(r?.categoria);
  return flujo === 'inversión' || INVESTMENT_TYPES.has(tipo) || INVESTMENT_CATEGORIES.has(categoria);
}

function isAdjustmentRecord(r) {
  return normalizeLower(r?.tipo) === 'ajuste' || normalizeLower(r?.tipo_flujo) === 'ajuste';
}

function isTransferRecord(r) {
  const flujo = normalizeLower(r?.tipo_flujo);
  const categoria = normalizeLower(r?.categoria);
  return flujo === 'transferencia interna' || categoria === 'transferencia';
}

function isDebtRecord(r) {
  const flujo = normalizeLower(r?.tipo_flujo);
  const categoria = normalizeLower(r?.categoria);
  const tipo = normalizeLower(r?.tipo);
  return flujo === 'deuda' || categoria === 'deudas / créditos' || tipo === 'pago';
}

function isOperationalIncome(r) {
  return normalizeLower(r?.tipo_flujo) === 'ingreso real';
}

function isOperationalExpense(r) {
  if (normalizeLower(r?.tipo_flujo) !== 'gasto') return false;
  if (isInvestmentRecord(r) || isDebtRecord(r) || isTransferRecord(r) || isAdjustmentRecord(r)) return false;
  return !OPERATIONAL_EXPENSE_EXCLUDED_CATEGORIES.has(normalizeLower(r?.categoria));
}

function isCompleteMonthKey(key) {
  const dates = state.records
    .map((r) => parseDate(r.fecha))
    .filter(Boolean)
    .sort((a, b) => b - a);
  const latest = dates[0];
  if (!latest) return true;
  const [year, month] = key.split('-').map(Number);
  const monthEnd = new Date(year, month, 0);
  return monthEnd <= latest;
}

function monthlyOperationalIncomeAverage(months, count = 3) {
  const complete = months.filter((m) => m.complete).slice(-count);
  return complete.length ? sum(complete.map((m) => m.income)) / complete.length : 0;
}

function totalMinimumPayments() {
  return (state.debts || []).reduce((acc, d) => acc + Number(d.pago_minimo || 0), 0);
}

function recordMonthKey(record) {
  const d = parseDate(record?.fecha);
  if (!d) return '';
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

function completeMonthRecords(records) {
  return records.filter((r) => {
    const key = recordMonthKey(r);
    return key && isCompleteMonthKey(key);
  });
}

function setPrivacyMode(enabled) {
  document.body.classList.toggle('privacy-on', !!enabled);
  if (els.privacyIcon) els.privacyIcon.textContent = enabled ? '🙈' : '👁';
  if (els.privacyLabel) els.privacyLabel.textContent = enabled ? 'Mostrar' : 'Ocultar';
  if (els.privacyBtn) {
    els.privacyBtn.setAttribute('aria-label', enabled ? 'Mostrar datos sensibles' : 'Ocultar datos sensibles');
    els.privacyBtn.setAttribute('title', enabled ? 'Mostrar datos sensibles' : 'Ocultar datos sensibles');
  }
  try {
    localStorage.setItem(PRIVACY_KEY, enabled ? '1' : '0');
  } catch (_) {}
}

function initPrivacyMode() {
  let enabled = false;
  try {
    enabled = localStorage.getItem(PRIVACY_KEY) === '1';
  } catch (_) {
    enabled = false;
  }
  setPrivacyMode(enabled);
}

function togglePrivacyMode() {
  const next = !document.body.classList.contains('privacy-on');
  setPrivacyMode(next);
}

window.togglePrivacyMode = togglePrivacyMode;

function setSelectOptions(select, values) {
  const current = select.value || 'all';
  while (select.options.length > 1) select.remove(1);
  values.forEach((v) => {
    const o = document.createElement('option');
    o.value = v;
    o.textContent = v;
    select.appendChild(o);
  });
  if ([...select.options].some((o) => o.value === current)) select.value = current;
}

function hydrateFilters(records) {
  const years = new Set();
  const types = new Set();
  const categories = new Set();
  const methods = new Set();

  for (const r of records) {
    const d = parseDate(r.fecha);
    if (d) years.add(String(d.getFullYear()));
    if (r.tipo) types.add(r.tipo);
    if (r.categoria) categories.add(r.categoria);
    if (r.metodo_pago) methods.add(r.metodo_pago);
  }

  setSelectOptions(els.year, [...years].sort());
  setSelectOptions(els.type, [...types].sort((a, b) => a.localeCompare(b)));
  setSelectOptions(els.category, [...categories].sort((a, b) => a.localeCompare(b)));
  setSelectOptions(els.method, [...methods].sort((a, b) => a.localeCompare(b)));

  while (els.month.options.length > 1) els.month.remove(1);
  monthNames.forEach((m, i) => {
    const o = document.createElement('option');
    o.value = String(i + 1);
    o.textContent = m;
    els.month.appendChild(o);
  });
}

function applyFilters() {
  const y = els.year.value;
  const m = els.month.value;
  const t = els.type.value;
  const c = els.category.value;
  const pm = els.method.value;
  const q = els.search.value.trim().toLowerCase();

  state.filtered = state.records.filter((r) => {
    const d = parseDate(r.fecha);
    if (!d) return false;
    if (y !== 'all' && String(d.getFullYear()) !== y) return false;
    if (m !== 'all' && String(d.getMonth() + 1) !== m) return false;
    if (t !== 'all' && r.tipo !== t) return false;
    if (c !== 'all' && r.categoria !== c) return false;
    if (pm !== 'all' && r.metodo_pago !== pm) return false;
    if (q) {
      const hay = `${r.descripcion || ''} ${r.notas || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  render();
}

function sum(arr) { return arr.reduce((a, b) => a + b, 0); }
function stdDev(values) {
  if (!values.length) return 0;
  const mean = sum(values) / values.length;
  const variance = sum(values.map((v) => (v - mean) ** 2)) / values.length;
  return Math.sqrt(variance);
}

function groupByMonth(records) {
  const map = new Map();
  for (const r of records) {
    const d = parseDate(r.fecha);
    if (!d) continue;
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
    if (!map.has(key)) {
      map.set(key, {
        key,
        label: `${monthNames[d.getMonth()]} ${d.getFullYear()}`,
        income: 0,
        expense: 0,
        complete: isCompleteMonthKey(key),
      });
    }
    const b = map.get(key);
    if (isOperationalIncome(r)) b.income += r.monto;
    else if (isOperationalExpense(r)) b.expense += r.monto;
  }
  const keys = [...map.keys()].sort();
  const rows = keys.map((k) => map.get(k));
  return {
    rows,
    completeRows: rows.filter((r) => r.complete),
    labels: rows.map((r) => r.complete ? r.label : `${r.label} (parcial)`),
    incomes: rows.map((r) => r.income),
    expenses: rows.map((r) => r.expense),
    completeLabels: rows.filter((r) => r.complete).map((r) => r.label),
    completeIncomes: rows.filter((r) => r.complete).map((r) => r.income),
    completeExpenses: rows.filter((r) => r.complete).map((r) => r.expense),
  };
}

function buildMonthlyKpiSeries(records) {
  const byMonth = new Map();

  for (const r of records) {
    const d = parseDate(r.fecha);
    if (!d) continue;
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
    if (!byMonth.has(key)) {
      byMonth.set(key, {
        label: `${monthNames[d.getMonth()]} ${d.getFullYear()}`,
        income: 0,
        expense: 0,
        daily: new Map(),
      });
    }

    const bucket = byMonth.get(key);
    if (isOperationalIncome(r)) bucket.income += Number(r.monto || 0);
    else if (isOperationalExpense(r)) bucket.expense += Number(r.monto || 0);

    const dayNet = isOperationalIncome(r) ? Number(r.monto || 0) : (isOperationalExpense(r) ? -Number(r.monto || 0) : 0);
    bucket.daily.set(r.fecha, (bucket.daily.get(r.fecha) || 0) + dayNet);
  }

  const keys = [...byMonth.keys()].sort();
  const completeKeys = keys.filter((k) => isCompleteMonthKey(k));
  const labels = completeKeys.map((k) => byMonth.get(k).label);
  const incomes = completeKeys.map((k) => byMonth.get(k).income);
  const expenses = completeKeys.map((k) => byMonth.get(k).expense);
  const nets = completeKeys.map((k) => byMonth.get(k).income - byMonth.get(k).expense);
  const savings = completeKeys.map((k) => {
    const b = byMonth.get(k);
    return b.income > 0 ? (b.income - b.expense) / b.income : 0;
  });
  const burns = completeKeys.map((_, i) => {
    const arr = expenses.slice(Math.max(0, i - 2), i + 1);
    return arr.length ? sum(arr) / arr.length : 0;
  });
  const vols = completeKeys.map((k) => stdDev([...byMonth.get(k).daily.values()]));

  return { labels, incomes, expenses, nets, savings, burns, vols };
}

function renderSparkline(name, canvas, values, color) {
  if (!canvas) return;
  destroyChart(name);
  const vals = values && values.length ? values : [0];

  state.charts[name] = new Chart(canvas, {
    type: 'line',
    data: {
      labels: vals.map((_, i) => i + 1),
      datasets: [{
        data: vals,
        borderColor: color,
        backgroundColor: hexToRgba(color, 0.18),
        fill: true,
        borderWidth: 2,
        tension: 0.3,
        pointRadius: 0,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      scales: {
        x: { display: false, grid: { display: false }, border: { display: false } },
        y: { display: false, grid: { display: false }, border: { display: false } },
      },
      elements: { line: { capBezierPoints: true } },
    },
  });
}

function updateKpiSparklines(records) {
  const s = buildMonthlyKpiSeries(records);
  renderSparkline('sparkIncome', els.sparkIncome, s.incomes, C.green);
  renderSparkline('sparkExpense', els.sparkExpense, s.expenses, C.red);
  renderSparkline('sparkNet', els.sparkNet, s.nets, C.amber);
  renderSparkline('sparkSaving', els.sparkSaving, s.savings, C.cyan);
  renderSparkline('sparkBurn', els.sparkBurn, s.burns, C.red);
  renderSparkline('sparkVolatility', els.sparkVolatility, s.vols, C.amber);
}

function updateKpis(records) {
  const incomes = records.filter((r) => isOperationalIncome(r)).map((r) => r.monto);
  const expenses = records.filter((r) => isOperationalExpense(r)).map((r) => r.monto);
  const income = sum(incomes);
  const expense = sum(expenses);
  const net = income - expense;
  const saving = income > 0 ? net / income : 0;

  const monthly = groupByMonth(records);
  const last3Expenses = monthly.completeExpenses.slice(-3);
  const burn = last3Expenses.length ? sum(last3Expenses) / last3Expenses.length : 0;

  const dailyMap = new Map();
  for (const r of records) {
    const v = isOperationalIncome(r) ? r.monto : (isOperationalExpense(r) ? -r.monto : 0);
    dailyMap.set(r.fecha, (dailyMap.get(r.fecha) || 0) + v);
  }
  const dailyNets = [...dailyMap.values()];
  const vol = stdDev(dailyNets);

  els.kIncome.textContent = moneyFmt.format(income);
  els.kExpense.textContent = moneyFmt.format(expense);
  els.kNet.textContent = moneyFmt.format(net);
  els.kSaving.textContent = pctFmt.format(saving);
  els.kBurn.textContent = moneyFmt.format(burn);
  els.kVol.textContent = moneyFmt.format(vol);

  const integrity = integritySeverity(state.integrityReport);
  els.ticker.textContent = `INTEGRIDAD ${integrity.label} | NET ${moneyFmt.format(net)} | BURN ${moneyFmt.format(burn)} | VOL ${moneyFmt.format(vol)} | RECORDS ${records.length}`;

  return { income, expense, net, saving, burn, vol, monthly };
}

function destroyChart(name) {
  if (state.charts[name]) {
    state.charts[name].destroy();
    state.charts[name] = null;
  }
}

function chartBaseScales() {
  return {
    x: {
      ticks: { color: C.muted, maxRotation: 0 },
      grid: { color: hexToRgba(C.grid, 0.5), drawBorder: false },
      border: { color: hexToRgba(C.grid, 0.25) },
    },
    y: {
      ticks: { color: C.muted },
      grid: { color: hexToRgba(C.grid, 0.6), drawBorder: false },
      border: { color: hexToRgba(C.grid, 0.25) },
    },
  };
}

function updateMonthlyChart(records) {
  destroyChart('monthly');
  const m = groupByMonth(records);

  const nComplete = m.completeRows.length;
  const nAll = m.rows.length;

  // 3-month rolling average expense projection
  const take = Math.min(3, nComplete);
  const recentExp = m.completeExpenses.slice(-take);
  const projExpense = take > 0 ? sum(recentExp) / recentExp.length : null;

  // Future month labels (2 months beyond last complete)
  const futureLabels = [];
  if (nComplete > 0 && projExpense !== null) {
    const lastKey = m.completeRows[nComplete - 1].key;
    const lastDate = parseDate(`${lastKey}-01`);
    for (let i = 1; i <= 2; i += 1) {
      const d = new Date(lastDate.getFullYear(), lastDate.getMonth() + i, 1);
      futureLabels.push(`${monthNames[d.getMonth()]} ${d.getFullYear()} ✦`);
    }
  }

  const allLabels = [...m.labels, ...futureLabels];
  const nFuture = futureLabels.length;

  const incomeData = [...m.incomes, ...Array(nFuture).fill(null)];
  const expenseData = [...m.expenses, ...Array(nFuture).fill(null)];

  const datasets = [
    {
      label: 'Ingresos',
      type: 'bar',
      data: incomeData,
      backgroundColor: hexToRgba(C.green, 0.78),
      borderColor: hexToRgba(C.green, 1),
      borderWidth: 1,
      borderRadius: 8,
      borderSkipped: false,
      maxBarThickness: 24,
      order: 1,
    },
    {
      label: 'Gastos',
      type: 'bar',
      data: expenseData,
      backgroundColor: hexToRgba(C.red, 0.72),
      borderColor: hexToRgba(C.red, 1),
      borderWidth: 1,
      borderRadius: 8,
      borderSkipped: false,
      maxBarThickness: 24,
      order: 2,
    },
  ];

  if (nFuture > 0 && projExpense !== null) {
    // Projection line: anchor at last complete expense, extend into future months
    const projLineData = new Array(allLabels.length).fill(null);
    projLineData[nComplete - 1] = m.completeExpenses[nComplete - 1];
    for (let i = 0; i < nFuture; i += 1) {
      projLineData[nAll + i] = projExpense;
    }
    datasets.push({
      label: 'Proyección gasto (estimado)',
      type: 'line',
      data: projLineData,
      borderColor: hexToRgba(C.red, 0.75),
      borderDash: [6, 4],
      borderWidth: 2,
      backgroundColor: 'transparent',
      pointRadius: 3,
      pointBackgroundColor: hexToRgba(C.red, 0.75),
      tension: 0,
      order: 0,
    });
  }

  state.charts.monthly = new Chart(document.getElementById('monthly-chart'), {
    type: 'bar',
    data: { labels: allLabels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: chartPlugins('top'),
      scales: {
        ...chartBaseScales(),
        y: { ...chartBaseScales().y, ticks: { color: C.muted, callback: (v) => moneyFmt.format(v) } },
      },
    },
  });
}

function updateCategoryChart(records) {
  destroyChart('category');
  const byCat = new Map();
  for (const r of records) {
    if (!isOperationalExpense(r)) continue;
    const key = r.categoria || 'Sin categoría';
    byCat.set(key, (byCat.get(key) || 0) + r.monto);
  }

  const totalExpense = sum([...byCat.values()]);
  const top = [...byCat.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  const topPct = top.map(([, amount]) => (totalExpense > 0 ? amount / totalExpense : 0));

  state.charts.category = new Chart(document.getElementById('category-chart'), {
    type: 'bar',
    data: {
      labels: top.map((x) => x[0]),
      datasets: [{
        label: 'Mix % del gasto',
        data: topPct,
        backgroundColor: hexToRgba(C.cyan, 0.7),
        borderColor: hexToRgba(C.cyan, 1),
        borderWidth: 1,
        borderRadius: 8,
        borderSkipped: false,
        maxBarThickness: 20,
      }],
    },
    options: {
      indexAxis: 'y',
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        ...chartPlugins('top'),
        tooltip: {
          ...chartPlugins('top').tooltip,
          callbacks: {
            label(ctx) {
              const pct = Number(ctx.raw || 0);
              const idx = ctx.dataIndex;
              const amount = top[idx]?.[1] || 0;
              return `${pctFmt.format(pct)} · ${moneyFmt.format(amount)}`;
            },
          },
        },
      },
      scales: {
        ...chartBaseScales(),
        x: {
          ...chartBaseScales().x,
          suggestedMax: 1,
          ticks: { color: C.muted, callback: (v) => pctFmt.format(Number(v || 0)) },
        },
      },
    },
  });

  const cfg = rules();
  const cutRuleByCategory = cfg?.leaks?.cut_by_category || {};
  const leakTopN = Number(cfg?.leaks?.top_n || 5);
  const defaultCutRate = Number(cfg?.leaks?.default_cut_rate || 0.1);

  els.leaks.innerHTML = '';
  top.slice(0, leakTopN).forEach(([cat, amount]) => {
    const pct = totalExpense > 0 ? amount / totalExpense : 0;
    const cutRate = Number(cutRuleByCategory[cat] ?? defaultCutRate);
    const savingPotential = amount * cutRate;
    const li = document.createElement('li');
    li.innerHTML = `${cat} · <span class="money expense">${moneyFmt.format(amount)}</span> (${pctFmt.format(pct)}) · recorte sug. ${Math.round(cutRate * 100)}% = <span class="money income">${moneyFmt.format(savingPotential)}</span>`;
    els.leaks.appendChild(li);
  });
}

function extractDebtEntity(record) {
  const hay = `${record?.descripcion || ''} ${record?.notas || ''}`.toLowerCase();
  const tags = [
    ['NU', /\bnu\b|tarjeta nu|cajita/],
    ['UALÁ', /\buala\b|ualá/],
    ['VEXI', /\bvexi\b/],
    ['GBM', /\bgbm\b/],
    ['AMEX', /\bamex\b|american express/],
    ['BBVA', /\bbbva\b/],
    ['SANTANDER', /\bsantander\b/],
    ['RAPPI', /\brappi\b/],
  ];

  for (const [name, re] of tags) {
    if (re.test(hay)) return name;
  }

  const cleaned = (record?.descripcion || 'Sin identificar')
    .replace(/\s+/g, ' ')
    .trim()
    .split(' ')
    .slice(0, 3)
    .join(' ');

  return cleaned || 'Sin identificar';
}

function renderDecisionActions(records, kpi) {
  const cfg = rules();
  const th = cfg?.decision_engine?.thresholds || {};
  const w = cfg?.decision_engine?.weights || {};
  const maxActions = Number(cfg?.decision_engine?.max_actions || 5);

  const today = new Date();
  const expenses = records.filter((r) => isOperationalExpense(r));
  const byCat = new Map();
  expenses.forEach((r) => byCat.set(r.categoria || 'Otros', (byCat.get(r.categoria || 'Otros') || 0) + Number(r.monto || 0)));
  const topCat = [...byCat.entries()].sort((a, b) => b[1] - a[1])[0];
  const topShare = topCat && kpi.expense > 0 ? topCat[1] / kpi.expense : 0;

  const dueSoonDays = Number(th.due_soon_days ?? 14);
  const dueSoon = (state.debts || [])
    .filter((d) => d.fecha_fin_estimada)
    .map((d) => ({ ...d, dueDate: new Date(`${d.fecha_fin_estimada}T00:00:00`) }))
    .filter((d) => !Number.isNaN(d.dueDate.getTime()))
    .map((d) => ({ ...d, days: Math.ceil((d.dueDate - today) / (1000 * 60 * 60 * 24)) }))
    .filter((d) => d.days >= 0 && d.days <= dueSoonDays)
    .sort((a, b) => a.days - b.days);

  const monthly = groupByMonth(records);
  const debtTotal = (state.debts || []).reduce((acc, d) => acc + Number(d.saldo_actual || 0), 0);
  const trailingIncome = monthlyOperationalIncomeAverage(monthly.completeRows, 3);
  const minimumPaymentLoad = trailingIncome > 0 ? totalMinimumPayments() / trailingIncome : Number.POSITIVE_INFINITY;
  const debtToIncome = trailingIncome > 0 ? debtTotal / trailingIncome : Number.POSITIVE_INFINITY;

  const recentNet = monthly.completeRows.length ? (
    monthly.completeRows[monthly.completeRows.length - 1].income - monthly.completeRows[monthly.completeRows.length - 1].expense
  ) : 0;

  const actions = [];

  if (dueSoon.length) {
    const d = dueSoon[0];
    const urgencyBonus = Math.max(0, dueSoonDays - d.days);
    actions.push({
      score: Number(w.due_soon ?? 100) + urgencyBonus,
      k: `Urgente (≤${dueSoonDays} días)`,
      v: `${d.deuda}: ${moneyFmt.format(Number(d.saldo_actual || 0))} vence en ${d.days} días`,
    });
  }

  const savingLow = Number(th.saving_rate_low ?? 0.1);
  if (kpi.saving < savingLow) {
    const gap = savingLow - kpi.saving;
    actions.push({
      score: Number(w.saving_low ?? 80) + Math.round(gap * 100),
      k: 'Ajuste de gasto',
      v: `Saving rate en ${pctFmt.format(kpi.saving)} (meta ${pctFmt.format(savingLow)}).`,
    });
  }

  const catHigh = Number(th.category_share_high ?? 0.28);
  if (topCat && topShare >= catHigh) {
    actions.push({
      score: Number(w.category_concentration ?? 60) + Math.round((topShare - catHigh) * 100),
      k: 'Foco categoría',
      v: `${topCat[0]} pesa ${pctFmt.format(topShare)} del gasto (${moneyFmt.format(topCat[1])}).`,
    });
  }

  const debtHigh = Number(th.debt_to_income_high ?? 1.2);
  if (Number.isFinite(debtToIncome) && debtToIncome >= debtHigh) {
    actions.push({
      score: Number(w.debt_pressure ?? 70) + Math.round((debtToIncome - debtHigh) * 10),
      k: 'Presión de deuda',
      v: `Saldo/ingreso trailing en ${debtToIncome.toFixed(2)}x; mínimos/ingreso ${pctFmt.format(minimumPaymentLoad)}.`,
    });
  }

  const netNegativeThreshold = Number(th.recent_net_negative ?? 0);
  if (recentNet <= netNegativeThreshold) {
    actions.push({
      score: Number(w.net_negative ?? 50) + Math.round(Math.abs(recentNet) / 1000),
      k: 'Neto último mes',
      v: `${moneyFmt.format(recentNet)} (${recentNet >= 0 ? 'positivo' : 'negativo'}).`,
    });
  }

  actions.push({
    score: Number(w.debt_summary ?? 30),
    k: 'Deuda total activa',
    v: `${moneyFmt.format(debtTotal)} en ${(state.debts || []).length} deudas registradas.`,
  });

  const ranked = actions.sort((a, b) => b.score - a.score).slice(0, maxActions);

  els.decisionActions.innerHTML = ranked
    .map((a) => `<article class="insight-item"><div class="k">${a.k}</div><div class="v">${a.v}</div></article>`)
    .join('');
}

function renderActiveDebts(records) {
  const debtRows = (state.debts || [])
    .filter((d) => Number(d?.saldo_actual || 0) > 0)
    .sort((a, b) => Number(b.saldo_actual || 0) - Number(a.saldo_actual || 0));

  els.activeDebts.innerHTML = '';

  if (debtRows.length) {
    els.activeDebtCount.textContent = `${debtRows.length} activas`;
    debtRows.slice(0, 8).forEach((d) => {
      const li = document.createElement('li');
      const inst = d.institucion ? ` (${d.institucion})` : '';
      const pagoMin = Number(d.pago_minimo || 0) > 0 ? ` · min ${moneyFmt.format(Number(d.pago_minimo || 0))}` : '';
      const fechaFin = d.fecha_fin_estimada ? ` · fin ${d.fecha_fin_estimada}` : '';
      li.innerHTML = `${d.deuda}${inst} · <span class="money expense">${moneyFmt.format(Number(d.saldo_actual || 0))}</span>${pagoMin}${fechaFin}`;
      els.activeDebts.appendChild(li);
    });
    return;
  }

  // Fallback por actividad de transacciones si no hay datos de hoja Deudas
  const debtRecords = records.filter((r) => {
    const flujo = normalizeLower(r?.tipo_flujo);
    const categoria = normalizeLower(r?.categoria);
    const tipo = normalizeLower(r?.tipo);
    return flujo === 'deuda' || categoria === 'deudas / créditos' || tipo === 'pago';
  });

  const grouped = new Map();
  debtRecords.forEach((r) => {
    const key = extractDebtEntity(r);
    if (!grouped.has(key)) grouped.set(key, { amount: 0, tx: 0, lastDate: r.fecha || '' });
    const row = grouped.get(key);
    row.amount += Number(r.monto || 0);
    row.tx += 1;
    if ((r.fecha || '') > row.lastDate) row.lastDate = r.fecha || row.lastDate;
  });

  const rows = [...grouped.entries()]
    .map(([entity, data]) => ({ entity, ...data }))
    .sort((a, b) => b.amount - a.amount)
    .slice(0, 8);

  els.activeDebtCount.textContent = rows.length ? `${rows.length} activas*` : '0 activas';

  if (!rows.length) {
    const li = document.createElement('li');
    li.textContent = 'Sin deudas activas en hoja Deudas.';
    els.activeDebts.appendChild(li);
    return;
  }

  rows.forEach((r) => {
    const li = document.createElement('li');
    li.innerHTML = `${r.entity} · <span class="money expense">${moneyFmt.format(r.amount)}</span> · ${r.tx} mov · últ: ${r.lastDate}`;
    els.activeDebts.appendChild(li);
  });
}

function updateRunrateChart(records) {
  destroyChart('runrate');
  const sorted = [...records].sort((a, b) => (a.fecha < b.fecha ? -1 : 1));
  let acc = 0;
  const labels = [];
  const vals = [];
  for (const r of sorted) {
    acc += isOperationalIncome(r) ? r.monto : (isOperationalExpense(r) ? -r.monto : 0);
    labels.push(r.fecha);
    vals.push(acc);
  }

  state.charts.runrate = new Chart(document.getElementById('runrate-chart'), {
    type: 'line',
    data: {
      labels,
      datasets: [{
        label: 'Neto acumulado',
        data: vals,
        borderColor: C.amber,
        backgroundColor: hexToRgba(C.amber, 0.16),
        fill: true,
        borderWidth: 2.2,
        tension: 0.22,
        pointRadius: 0,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: chartPlugins('top'),
      scales: {
        ...chartBaseScales(),
        y: { ...chartBaseScales().y, ticks: { color: C.muted, callback: (v) => moneyFmt.format(v) } },
      },
    },
  });
}

function updateMethodChart(records) {
  destroyChart('method');
  const byMethod = new Map();
  for (const r of records) {
    if (!isOperationalExpense(r)) continue;
    const key = r.metodo_pago || 'Sin método';
    byMethod.set(key, (byMethod.get(key) || 0) + r.monto);
  }
  const rows = [...byMethod.entries()].sort((a, b) => b[1] - a[1]).slice(0, 7);

  state.charts.method = new Chart(document.getElementById('method-chart'), {
    type: 'doughnut',
    data: {
      labels: rows.map((x) => x[0]),
      datasets: [{
        data: rows.map((x) => x[1]),
        backgroundColor: [
          hexToRgba(C.amber, 0.9),
          hexToRgba(C.cyan, 0.82),
          hexToRgba(C.green, 0.82),
          hexToRgba(C.red, 0.82),
          'rgba(158,203,255,0.65)',
          'rgba(134,134,139,0.75)',
          'rgba(245,245,247,0.42)',
        ],
        borderColor: hexToRgba(C.panel, 0.95),
        borderWidth: 1,
        hoverOffset: 6,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: '64%',
      plugins: chartPlugins('bottom'),
    },
  });
}

function updateForecastChart(records) {
  destroyChart('forecast');
  const monthly = groupByMonth(records);
  const labels = [...monthly.completeLabels];
  const observed = monthly.completeIncomes.map((v, i) => v - monthly.completeExpenses[i]);

  if (!observed.length) {
    state.charts.forecast = new Chart(document.getElementById('forecast-chart'), {
      type: 'line',
      data: {
        labels: ['No data'],
        datasets: [{ label: 'Forecast', data: [0], borderColor: C.amber, pointRadius: 0, borderWidth: 2 }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: chartPlugins('top'),
      },
    });
    return;
  }

  const n = observed.length;
  const take = Math.min(4, n);
  const recent = observed.slice(-take);
  const trend = take > 1 ? (recent[recent.length - 1] - recent[0]) / (take - 1) : 0;
  const baseline = sum(recent) / recent.length;

  const projected = [];
  for (let i = 1; i <= 2; i += 1) {
    projected.push(baseline + trend * i);
  }

  const lastComplete = monthly.completeRows[monthly.completeRows.length - 1];
  const lastDate = lastComplete ? parseDate(`${lastComplete.key}-01`) : (parseDate(records.map((r) => r.fecha).sort().slice(-1)[0]) || new Date());
  const futureLabels = [];
  for (let i = 1; i <= 2; i += 1) {
    const d = new Date(lastDate.getFullYear(), lastDate.getMonth() + i, 1);
    futureLabels.push(`${monthNames[d.getMonth()]} ${d.getFullYear()}*`);
  }

  const fullLabels = [...labels, ...futureLabels];
  const hist = [...observed, null, null];
  const fcast = new Array(observed.length - 1).fill(null).concat([observed[observed.length - 1], ...projected]);

  state.charts.forecast = new Chart(document.getElementById('forecast-chart'), {
    type: 'line',
    data: {
      labels: fullLabels,
      datasets: [
        {
          label: 'Neto histórico',
          data: hist,
          borderColor: C.cyan,
          backgroundColor: hexToRgba(C.cyan, 0.12),
          borderWidth: 2.2,
          pointRadius: 0,
          fill: true,
          tension: 0.24,
        },
        {
          label: 'Proyección',
          data: fcast,
          borderColor: C.amber,
          borderDash: [5, 5],
          backgroundColor: 'transparent',
          borderWidth: 2,
          pointRadius: 0,
          tension: 0.24,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: chartPlugins('top'),
      scales: {
        ...chartBaseScales(),
        y: { ...chartBaseScales().y, ticks: { color: C.muted, callback: (v) => moneyFmt.format(v) } },
      },
    },
  });
}

function quadrantCoordinates(category) {
  const m = {
    'Renta / Hipoteca': [1, 1],
    'Servicios (luz, agua, gas)': [1.5, 1],
    'Internet / Teléfono': [1.8, 1.2],
    'Supermercado': [2.2, 2],
    'Salud / Médico': [1.4, 1.4],
    'Gasolina / Transporte': [2.5, 1.8],
    'Deudas / Créditos': [1.1, 0.8],
    'Ahorro / Inversión': [1.3, 2.2],
    'Educación / Cursos': [2.8, 3.8],
    'Suscripciones (Netflix, Spotify...)': [3.2, 3.2],
    'Restaurantes / Delivery': [3.8, 3.1],
    'Compras no esenciales': [4.3, 4.2],
    'Ropa / Calzado': [4.1, 3.7],
    'Viajes / Vacaciones': [4.6, 4.8],
    'Otros': [3, 2.7],
  };
  return m[category] || [3, 3];
}

function updateQuadrantChart(records) {
  destroyChart('quadrant');
  const byCat = new Map();
  records.forEach((r) => {
    if (!isOperationalExpense(r)) return;
    const key = r.categoria || 'Otros';
    byCat.set(key, (byCat.get(key) || 0) + r.monto);
  });

  const bubbles = [...byCat.entries()].map(([category, amount]) => {
    const [x, y] = quadrantCoordinates(category);
    return { x, y, r: Math.max(6, Math.min(28, Math.sqrt(amount) / 2.5)), category, amount };
  });

  state.charts.quadrant = new Chart(document.getElementById('quadrant-chart'), {
    type: 'bubble',
    data: {
      datasets: [{
        label: 'Categorías de gasto',
        data: bubbles,
        backgroundColor: hexToRgba(C.cyan, 0.34),
        borderColor: hexToRgba(C.cyan, 0.9),
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        ...chartPlugins('top'),
        tooltip: {
          ...chartPlugins('top').tooltip,
          callbacks: {
            label(ctx) {
              const d = ctx.raw;
              return `${d.category}: ${moneyFmt.format(d.amount)}`;
            },
          },
        },
      },
      scales: {
        x: { min: 0.5, max: 5, title: { display: true, text: 'Necesidad → Deseo', color: C.muted }, ticks: { color: C.muted }, grid: { color: C.grid } },
        y: { min: 0.5, max: 5, title: { display: true, text: 'Utilidad baja → alta', color: C.muted }, ticks: { color: C.muted }, grid: { color: C.grid } },
      },
    },
  });
}

function renderRiskCockpit(records, kpi) {
  const expenses = records.filter((r) => isOperationalExpense(r)).map((r) => r.monto);
  const p90 = expenses.length ? [...expenses].sort((a, b) => a - b)[Math.floor(0.9 * (expenses.length - 1))] : 0;
  const highTicketShare = expenses.length ? expenses.filter((v) => v >= p90).length / expenses.length : 0;

  const monthly = groupByMonth(records);
  const trailingIncome = monthlyOperationalIncomeAverage(monthly.completeRows, 3);
  const debtTotal = (state.debts || []).reduce((acc, d) => acc + Number(d.saldo_actual || 0), 0);
  const debtBalanceRatio = trailingIncome > 0 ? debtTotal / trailingIncome : 0;
  const minPaymentRatio = trailingIncome > 0 ? totalMinimumPayments() / trailingIncome : 0;

  const riskScore = Math.min(100, Math.round((Math.max(0, -kpi.net) / (kpi.expense || 1)) * 40 + highTicketShare * 30 + Math.min(1, minPaymentRatio) * 30));

  const rows = [
    {
      k: 'Risk score',
      v: `${riskScore}/100 <span class="status">${riskScore > 65 ? 'ALTO' : riskScore > 40 ? 'MEDIO' : 'BAJO'}</span>`,
    },
    { k: 'Concentración tickets altos', v: pctFmt.format(highTicketShare) },
    { k: 'Presión saldo deuda', v: trailingIncome > 0 ? `${debtBalanceRatio.toFixed(2)}x ingreso trailing` : 'n/a' },
    { k: 'Carga mínimos deuda', v: trailingIncome > 0 ? pctFmt.format(minPaymentRatio) : 'n/a' },
    { k: 'Burn vs ingreso', v: kpi.income ? pctFmt.format(kpi.burn / kpi.income) : 'n/a' },
    { k: 'Volatilidad neta diaria', v: moneyFmt.format(kpi.vol) },
  ];

  els.riskCockpit.innerHTML = rows
    .map((r) => `<article class="insight-item"><div class="k">${r.k}</div><div class="v">${r.v}</div></article>`)
    .join('');
}

function renderBoardSummary(records, kpi) {
  const expenses = records.filter((r) => isOperationalExpense(r));
  const income = records.filter((r) => isOperationalIncome(r));
  const recurring = expenses.filter((r) => /suscrip|netflix|spotify|claude|chatgpt|proton|cursor/i.test(r.descripcion)).reduce((a, r) => a + r.monto, 0);
  const recurringRatio = kpi.expense ? recurring / kpi.expense : 0;
  const avgIncomeTx = income.length ? sum(income.map((r) => r.monto)) / income.length : 0;

  const cards = [
    { label: 'Cash runway (meses)', value: kpi.burn > 0 && kpi.net > 0 ? (kpi.net / kpi.burn).toFixed(1) : '0.0', hint: 'estimado con neto actual / burn' },
    { label: 'Recurring stack', value: moneyFmt.format(recurring), hint: `${pctFmt.format(recurringRatio)} del gasto total` },
    { label: 'Avg ticket ingreso', value: moneyFmt.format(avgIncomeTx), hint: `sobre ${income.length} movimientos` },
    { label: 'Recomendación', value: kpi.saving < 0.15 ? 'Recortar 10-15% variable' : 'Escalar inversión', hint: kpi.saving < 0.15 ? 'delivery/suscripciones/compras no esenciales' : 'mantener buffer + aportar a inversión' },
  ];

  els.boardSummary.innerHTML = cards.map((c) => `
    <article class="summary-card">
      <div class="label">${c.label}</div>
      <div class="value">${c.value}</div>
      <div class="hint">${c.hint}</div>
    </article>
  `).join('');
}

function renderMonthlyPnl(records) {
  const monthly = groupByMonth(records);
  els.pnlBody.innerHTML = '';

  monthly.labels.forEach((label, i) => {
    const income = monthly.incomes[i] || 0;
    const expense = monthly.expenses[i] || 0;
    const net = income - expense;
    const savingRate = income > 0 ? net / income : 0;

    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${label}</td>
      <td class="money income">${moneyFmt.format(income)}</td>
      <td class="money expense">${moneyFmt.format(expense)}</td>
      <td class="money ${net >= 0 ? 'income' : 'expense'}">${moneyFmt.format(net)}</td>
      <td>${pctFmt.format(savingRate)}</td>
    `;
    els.pnlBody.appendChild(tr);
  });
}

function renderCfoInsights(records, kpi) {
  const expenses = records.filter((r) => isOperationalExpense(r));
  const byCat = new Map();
  expenses.forEach((r) => byCat.set(r.categoria || 'Otros', (byCat.get(r.categoria || 'Otros') || 0) + r.monto));
  const topCat = [...byCat.entries()].sort((a, b) => b[1] - a[1])[0];
  const topCatShare = topCat && kpi.expense > 0 ? topCat[1] / kpi.expense : 0;

  const monthly = groupByMonth(records);
  const last = monthly.completeExpenses[monthly.completeExpenses.length - 1] || 0;
  const prev = monthly.completeExpenses[monthly.completeExpenses.length - 2] || 0;
  const momExpense = prev > 0 ? (last - prev) / prev : 0;

  const methodSpend = new Map();
  expenses.forEach((r) => methodSpend.set(r.metodo_pago || 'Sin método', (methodSpend.get(r.metodo_pago || 'Sin método') || 0) + r.monto));
  const topMethod = [...methodSpend.entries()].sort((a, b) => b[1] - a[1])[0];

  const insights = [
    {
      k: 'Concentración principal',
      v: `${topCat ? topCat[0] : 'N/A'} (${pctFmt.format(topCatShare)} del gasto)`,
    },
    {
      k: 'Variación MoM de gasto',
      v: `${pctFmt.format(momExpense)} (${momExpense > 0 ? 'subiendo' : 'bajando'})`,
    },
    {
      k: 'Canal dominante de salida',
      v: `${topMethod ? topMethod[0] : 'N/A'} (${topMethod ? moneyFmt.format(topMethod[1]) : '$0'})`,
    },
    {
      k: 'Capacidad de ahorro',
      v: `${pctFmt.format(kpi.saving)} ${kpi.saving < 0.15 ? '(debajo objetivo 15%)' : '(saludable)'}`,
    },
  ];

  els.cfoInsights.innerHTML = insights
    .map((x) => `<article class="insight-item"><div class="k">${x.k}</div><div class="v">${x.v}</div></article>`)
    .join('');
}

function renderAnomalies(records) {
  const expenses = completeMonthRecords(records).filter((r) => isOperationalExpense(r));
  const vals = expenses.map((r) => r.monto);
  const mean = vals.length ? sum(vals) / vals.length : 0;
  const sd = stdDev(vals) || 1;

  const anomalies = expenses
    .map((r) => ({ ...r, z: (r.monto - mean) / sd }))
    .filter((r) => r.z >= 2.2)
    .sort((a, b) => b.z - a.z)
    .slice(0, 20);

  els.anomalyBody.innerHTML = '';
  if (!anomalies.length) {
    const tr = document.createElement('tr');
    tr.innerHTML = '<td colspan="4">Sin anomalías altas en el filtro actual.</td>';
    els.anomalyBody.appendChild(tr);
    return;
  }

  anomalies.forEach((r) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${r.fecha}</td>
      <td>${r.descripcion}</td>
      <td class="money expense">${moneyFmt.format(r.monto)}</td>
      <td class="badge-alert">${r.z.toFixed(2)}</td>
    `;
    els.anomalyBody.appendChild(tr);
  });
}

function renderTable(records) {
  const sorted = [...records].sort((a, b) => (a.fecha < b.fecha ? 1 : -1));
  els.txBody.innerHTML = '';
  const maxRows = 300;
  sorted.slice(0, maxRows).forEach((r) => {
    const tr = document.createElement('tr');
    const cls = isOperationalIncome(r) ? 'income' : (isOperationalExpense(r) ? 'expense' : '');
    const sign = isOperationalIncome(r) ? '+' : (isOperationalExpense(r) ? '-' : '·');
    tr.innerHTML = `
      <td>${r.fecha}</td>
      <td>${r.descripcion || ''}</td>
      <td>${r.categoria || ''}</td>
      <td>${r.tipo || ''}</td>
      <td class="money ${cls}">${sign} ${moneyFmt.format(r.monto)}</td>
      <td>${r.metodo_pago || ''}</td>
    `;
    els.txBody.appendChild(tr);
  });
  els.tableCount.textContent = `${sorted.length} rows${sorted.length > maxRows ? ` / showing ${maxRows}` : ''}`;
}

function getMergedBudgetTargets() {
  const base = state.budgetTargets || { monthly_targets: {}, savings_rate_target: 0.20 };
  let overrides = {};
  try {
    const raw = localStorage.getItem(BUDGET_OVERRIDES_KEY);
    if (raw) overrides = JSON.parse(raw);
  } catch (_) {}
  const merged = { ...base.monthly_targets };
  Object.keys(overrides).forEach((k) => { merged[k] = Number(overrides[k]) || 0; });
  return { monthly_targets: merged, savings_rate_target: Number(overrides.__savings_rate ?? base.savings_rate_target ?? 0.20) };
}

function saveBudgetOverride(category, value) {
  let overrides = {};
  try {
    const raw = localStorage.getItem(BUDGET_OVERRIDES_KEY);
    if (raw) overrides = JSON.parse(raw);
  } catch (_) {}
  overrides[category] = Number(value) || 0;
  try { localStorage.setItem(BUDGET_OVERRIDES_KEY, JSON.stringify(overrides)); } catch (_) {}
}

function renderBudgetVsActual(records) {
  if (!els.budgetVsActual) return;
  const targets = getMergedBudgetTargets();
  const mt = targets.monthly_targets;

  // Get current month's actuals
  const today = new Date();
  const currentKey = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;
  const currentMonth = records.filter((r) => {
    const d = parseDate(r.fecha);
    if (!d) return false;
    const k = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
    return k === currentKey;
  });

  const byCat = new Map();
  currentMonth.forEach((r) => {
    if (!isOperationalExpense(r)) return;
    const key = r.categoria || 'Otros';
    byCat.set(key, (byCat.get(key) || 0) + r.monto);
  });

  // Build comparison rows: union of budget categories and actuals
  const allCats = new Set([...Object.keys(mt), ...byCat.keys()]);
  const hasAnyTarget = Object.values(mt).some((v) => v > 0);

  if (!hasAnyTarget) {
    els.budgetVsActual.innerHTML = `
      <div class="budget-no-targets">
        <span>Sin metas de presupuesto configuradas.</span>
        <button class="terminal-btn" onclick="window.toggleBudgetEditor()">Configurar ahora →</button>
      </div>`;
    return;
  }

  const rows = [...allCats]
    .map((cat) => ({ cat, budget: Number(mt[cat] || 0), actual: byCat.get(cat) || 0 }))
    .filter((r) => r.budget > 0 || r.actual > 0)
    .sort((a, b) => b.actual - a.actual);

  els.budgetVsActual.innerHTML = rows.map((r) => {
    const pct = r.budget > 0 ? Math.min(r.actual / r.budget, 1) : 1;
    const overPct = r.budget > 0 && r.actual > r.budget ? (r.actual - r.budget) / r.budget : 0;
    const tone = r.budget <= 0 ? 'neutral' : (r.actual > r.budget ? 'red' : (pct >= 0.8 ? 'amber' : 'green'));
    const barPct = r.budget > 0 ? Math.min(pct * 100, 100) : 100;
    const label = r.budget > 0
      ? `${moneyFmt.format(r.actual)} / ${moneyFmt.format(r.budget)}${overPct > 0 ? ` <span class="budget-over">+${pctFmt.format(overPct)}</span>` : ''}`
      : `${moneyFmt.format(r.actual)} <span class="budget-no-limit">(sin meta)</span>`;
    return `
      <div class="budget-row">
        <div class="budget-cat">${r.cat}</div>
        <div class="budget-bar-wrap">
          <div class="budget-bar ${tone}" style="width:${barPct}%"></div>
        </div>
        <div class="budget-amounts">${label}</div>
      </div>`;
  }).join('');
}

function renderBudgetEditor() {
  if (!els.budgetEditor) return;
  const targets = getMergedBudgetTargets();
  const mt = targets.monthly_targets;
  const cats = Object.keys(mt);

  els.budgetEditor.innerHTML = `
    <div class="budget-editor-grid">
      ${cats.map((cat) => `
        <label class="budget-editor-row">
          <span class="budget-editor-label">${cat}</span>
          <input class="budget-editor-input" type="number" min="0" step="100"
            data-cat="${cat}" value="${mt[cat] || 0}" placeholder="0" />
        </label>`).join('')}
      <label class="budget-editor-row">
        <span class="budget-editor-label">Meta % ahorro</span>
        <input class="budget-editor-input" type="number" min="0" max="100" step="1"
          data-cat="__savings_rate" value="${Math.round((targets.savings_rate_target || 0.20) * 100)}" placeholder="20" />
      </label>
    </div>
    <div class="budget-editor-actions">
      <button class="terminal-btn" onclick="window.applyBudgetEdits()">Guardar</button>
      <button class="terminal-btn" onclick="window.toggleBudgetEditor()">Cancelar</button>
    </div>`;
}

window.toggleBudgetEditor = function () {
  if (!els.budgetEditor) return;
  const hidden = els.budgetEditor.classList.toggle('hidden');
  if (!hidden) renderBudgetEditor();
};

window.applyBudgetEdits = function () {
  if (!els.budgetEditor) return;
  const inputs = els.budgetEditor.querySelectorAll('.budget-editor-input');
  inputs.forEach((inp) => {
    const cat = inp.getAttribute('data-cat');
    if (!cat) return;
    const val = cat === '__savings_rate' ? (Number(inp.value) || 0) / 100 : Number(inp.value) || 0;
    saveBudgetOverride(cat, val);
  });
  els.budgetEditor.classList.add('hidden');
  render();
};

function renderSavingsRateKpi(records) {
  const monthly = groupByMonth(records);
  const targets = getMergedBudgetTargets();
  const savingsTarget = targets.savings_rate_target ?? 0.20;

  // Trailing 3-month savings rate from complete months
  const complete = monthly.completeRows.slice(-3);
  let trailingSavings = 0;
  if (complete.length > 0) {
    const totalInc = sum(complete.map((m) => m.income));
    const totalExp = sum(complete.map((m) => m.expense));
    trailingSavings = totalInc > 0 ? (totalInc - totalExp) / totalInc : 0;
  }

  // Trend: compare last month vs 2 months ago
  const completeAll = monthly.completeRows;
  let trendArrow = '';
  if (completeAll.length >= 2) {
    const last = completeAll[completeAll.length - 1];
    const prev = completeAll[completeAll.length - 2];
    const lastRate = last.income > 0 ? (last.income - last.expense) / last.income : 0;
    const prevRate = prev.income > 0 ? (prev.income - prev.expense) / prev.income : 0;
    const delta = lastRate - prevRate;
    trendArrow = delta >= 0.005 ? ' ↑' : (delta <= -0.005 ? ' ↓' : ' →');
  }

  const meetsTarget = trailingSavings >= savingsTarget;
  const badgeTone = meetsTarget ? 'green' : (trailingSavings >= savingsTarget * 0.7 ? 'amber' : 'red');

  if (els.kSavingTargetBadge) {
    els.kSavingTargetBadge.textContent = `meta ${pctFmt.format(savingsTarget)}`;
    els.kSavingTargetBadge.className = `kpi-target-badge ${badgeTone}`;
  }
  if (els.kSavingTrend) {
    els.kSavingTrend.textContent = `3m: ${pctFmt.format(trailingSavings)}${trendArrow}`;
    els.kSavingTrend.className = `kpi-trend-line ${badgeTone}`;
  }
}

function render() {
  refreshThemeColors();
  applyChartDefaults();
  renderIntegrityStatus();
  const data = state.filtered;
  const kpi = updateKpis(data);
  updateKpiSparklines(data);
  updateMonthlyChart(data);
  updateCategoryChart(data);
  updateRunrateChart(data);
  updateMethodChart(data);
  updateForecastChart(data);
  updateQuadrantChart(data);
  renderDecisionActions(data, kpi);
  renderActiveDebts(data);
  renderRiskCockpit(data, kpi);
  renderBoardSummary(data, kpi);
  renderMonthlyPnl(data);
  renderCfoInsights(data, kpi);
  renderAnomalies(data);
  renderTable(data);
  renderBudgetVsActual(state.records);
  renderSavingsRateKpi(state.records);
}

async function loadDecisionRules() {
  state.decisionRules = DEFAULT_DECISION_RULES;
  try {
    const res = await fetch('./data/decision_rules.json', { cache: 'no-store' });
    if (!res.ok) return;
    const payload = await res.json();
    state.decisionRules = mergeRules(DEFAULT_DECISION_RULES, payload || {});
  } catch (_) {
    state.decisionRules = DEFAULT_DECISION_RULES;
  }
}

async function loadIntegrityReport() {
  try {
    const res = await fetch('./data/integrity_report.json', { cache: 'no-store' });
    if (!res.ok) throw new Error(`No se pudo cargar reporte (${res.status})`);
    state.integrityReport = await res.json();
  } catch (err) {
    console.error(err);
    state.integrityReport = null;
  }
  renderIntegrityStatus();
}

async function loadBudgetTargets() {
  try {
    const res = await fetch('./data/budget_targets.json', { cache: 'no-store' });
    if (!res.ok) return;
    state.budgetTargets = await res.json();
  } catch (_) {
    state.budgetTargets = { monthly_targets: {}, savings_rate_target: 0.20 };
  }
}

async function loadData() {
  const res = await fetch('./data/transacciones.json', { cache: 'no-store' });
  if (!res.ok) throw new Error(`No se pudo cargar JSON (${res.status})`);
  const payload = await res.json();
  state.records = payload.records || [];
  state.filtered = [...state.records];
  state.debts = payload.debts || [];
  if (!state.integrityReport && payload.integrity_counts) {
    state.integrityReport = { counts: payload.integrity_counts };
  }

  const debtMeta = state.debts.length ? ` | DEUDAS: ${state.debts.length} (${moneyFmt.format(payload.debt_total || 0)})` : '';
  const integrity = integritySeverity(state.integrityReport);
  const integrityMeta = state.integrityReport?.counts ? ` | INTEGRIDAD: ${integrity.label}` : '';
  els.sourceMeta.textContent = `SRC: ${payload.source_file} | N: ${payload.count}${debtMeta}${integrityMeta} | TS: ${payload.generated_at}`;
  hydrateFilters(state.records);
  applyFilters();
}

async function refreshFromExcel() {
  const prevLabel = els.reloadBtn.textContent;
  els.reloadBtn.disabled = true;
  els.reloadBtn.textContent = 'Actualizando…';

  try {
    const refreshRes = await fetch('/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store',
    });

    if (!refreshRes.ok) {
      throw new Error(`No se pudo refrescar desde Excel (${refreshRes.status})`);
    }

    const refreshPayload = await refreshRes.json().catch(() => ({}));
    if (refreshPayload.ok === false) {
      throw new Error(refreshPayload.error || 'Falló la exportación del Excel');
    }

    await Promise.all([loadDecisionRules(), loadIntegrityReport(), loadBudgetTargets()]);
    await loadData();
  } catch (err) {
    // Fallback: al menos recargar JSON actual para no romper UX en servidor estático
    await Promise.all([loadDecisionRules(), loadIntegrityReport(), loadBudgetTargets()]);
    await loadData();
    const current = els.sourceMeta.textContent;
    els.sourceMeta.textContent = `⚠️ No pude correr export automático. Mostrando último JSON disponible. (${err.message}) | ${current}`;
  } finally {
    els.reloadBtn.disabled = false;
    els.reloadBtn.textContent = prevLabel;
  }
}

function bindEvents() {
  [els.year, els.month, els.type, els.category, els.method].forEach((el) => el.addEventListener('change', applyFilters));
  els.search.addEventListener('input', applyFilters);
  els.reloadBtn.addEventListener('click', refreshFromExcel);
  // Si el botón ya trae onclick inline (fallback), no duplicar toggle por click.
  if (els.privacyBtn && !els.privacyBtn.getAttribute('onclick')) {
    els.privacyBtn.addEventListener('click', togglePrivacyMode);
  }
  document.addEventListener('keydown', (e) => {
    if ((e.key || '').toLowerCase() === 'v') togglePrivacyMode();
  });
}

function updateSyncBadge(status) {
  const badge = els.syncBadge;
  if (!badge) return;

  if (!status) {
    badge.className = 'sync-badge';
    badge.title = 'Estado de sincronización desconocido (servidor estático)';
    return;
  }

  const { stale_seconds, last_error, last_refresh_ok } = status;
  const staleMin = stale_seconds > 0 ? Math.round(stale_seconds / 60) : 0;

  if (last_error && last_refresh_ok === false && !last_error.includes('lock')) {
    badge.className = 'sync-badge error';
    badge.title = `Error de sincronización: ${last_error}`;
  } else if (stale_seconds > 0) {
    badge.className = 'sync-badge stale';
    const reason = last_error?.includes('lock') ? ' (Excel abierto)' : '';
    badge.title = `Excel más nuevo que el JSON en ${staleMin}m${reason}`;
  } else {
    badge.className = 'sync-badge ok';
    const ts = status.json_mtime ? new Date(status.json_mtime).toLocaleTimeString('es-MX') : '';
    badge.title = `Datos al día${ts ? ` · actualizado ${ts}` : ''}`;
  }
}

async function pollFinanzasStatus() {
  try {
    const res = await fetch('/api/finanzas/status', { cache: 'no-store' });
    if (!res.ok) throw new Error(`status ${res.status}`);
    const status = await res.json();
    updateSyncBadge(status);
  } catch (_) {
    updateSyncBadge(null);
  }
}

(async function init() {
  bindEvents();
  initPrivacyMode();
  try {
    await Promise.all([loadDecisionRules(), loadIntegrityReport(), loadBudgetTargets()]);
    await loadData();
  } catch (err) {
    console.error(err);
    els.sourceMeta.textContent = `ERROR: ${err.message}`;
  }
  pollFinanzasStatus();
  setInterval(pollFinanzasStatus, 30_000);
})();
