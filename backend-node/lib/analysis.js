'use strict';
/* M4 分析模块：7 个确定性模块 + ECharts option + 结果信封与哈希。 */
const { payloadHash, nowCST, round, ok400, normSf } = require('./util');

function _meta(name, label, kind, opts = {}) {
  const item = { name, label, kind, required: Boolean(opts.required), help: opts.help || '' };
  if (opts.default !== undefined) item.default = opts.default;
  if (opts.options) item.options = opts.options;
  if (opts.column_types) item.column_types = opts.column_types;
  if (opts.split) item.split = true;
  return item;
}

function tableSpec(columns, rows) { return { columns, rows }; }

function axisOption(title, yName) {
  return {
    title: { text: title, left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'axis' },
    grid: { left: 60, right: 30, top: 40, bottom: 60 },
    xAxis: { type: 'category', data: [] },
    yAxis: { type: 'value', name: yName || '' },
    series: [],
  };
}

function colIndexOf(ctx, name) {
  const idx = ctx.columns.findIndex(c => c.toLowerCase() === String(name).toLowerCase());
  if (idx === -1) throw ok400('column_not_found', '列不存在: ' + name,
    '可用列: ' + ctx.columns.join(', '));
  return idx;
}

function requireColumn(ctx, name, label) {
  if (!name) throw ok400('invalid_params', '缺少必填参数: ' + (label || name),
    '对照 /api/analysis/modules 的参数说明修正');
  return colIndexOf(ctx, name);
}

function numericCols(ctx, selected) {
  let idxs = ctx.dtypes.map((d, i) => (d === 'numeric' ? i : -1)).filter(i => i >= 0);
  if (selected && selected.length) {
    idxs = selected.map(c => {
      const i = colIndexOf(ctx, c);
      if (ctx.dtypes[i] !== 'numeric') {
        throw ok400('invalid_params', '列不是数值类型: ' + c, '仅支持数值列');
      }
      return i;
    });
  }
  if (!idxs.length) throw ok400('no_numeric_columns', '数据集没有数值列', '选择含数值列的数据集');
  return idxs.slice(0, 12);
}

// ---------- 各模块 ----------

function runDescribe(ctx) {
  const wanted = (ctx.params.columns || []).slice(0, 50);
  const idxs = wanted.length ? wanted.map(c => colIndexOf(ctx, c))
    : ctx.columns.map((_, i) => i).slice(0, 50);
  const rowsOut = [];
  for (const ci of idxs) {
    const name = ctx.columns[ci];
    const values = ctx.rows.map(r => r[ci]).filter(v => v !== null && v !== undefined);
    const isNum = ctx.dtypes[ci] === 'numeric' && values.every(v => typeof v === 'number');
    const distinct = new Set(values.map(String)).size;
    let mean = '', std = '', min = '', p25 = '', p50 = '', p75 = '', max = '';
    if (isNum && values.length) {
      const s = values.slice().sort((a, b) => a - b);
      const q = p => s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))];
      mean = round(values.reduce((a, b) => a + b, 0) / values.length, 4);
      const variance = values.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(1, values.length - 1);
      std = round(Math.sqrt(variance), 4);
      min = round(s[0], 4); p25 = round(q(0.25), 4); p50 = round(q(0.5), 4);
      p75 = round(q(0.75), 4); max = round(s[s.length - 1], 4);
    } else if (values.length) {
      const counts = new Map();
      for (const v of values) counts.set(v, (counts.get(v) || 0) + 1);
      const top = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, ctx.params.top_n || 5);
      mean = 'Top: ' + top.map(([v, c]) => `${v}(${c})`).join(' ');
    }
    rowsOut.push([name, isNum ? 'numeric' : (ctx.dtypes[ci] || 'string'),
      values.length, ctx.rows.length - values.length, distinct,
      mean, std, min, p25, p50, p75, max]);
  }
  return {
    data: {
      rows: ctx.rows.length,
      columns_analyzed: idxs.length,
      table: tableSpec(['字段', '类型', '非空', '缺失', '唯一值', '均值', '标准差', '最小', 'P25', '中位数', 'P75', '最大'], rowsOut),
    },
    chart: null,
  };
}

function runMissing(ctx) {
  const wanted = ctx.params.columns || [];
  const idxs = wanted.length ? wanted.map(c => colIndexOf(ctx, c))
    : ctx.columns.map((_, i) => i);
  const entries = idxs.map(ci => {
    const values = ctx.rows.map(r => r[ci]).filter(v => v !== null && v !== undefined);
    return {
      name: ctx.columns[ci], dtype: ctx.dtypes[ci] || 'string',
      null_count: ctx.rows.length - values.length,
      null_ratio: round((ctx.rows.length - values.length) / Math.max(1, ctx.rows.length), 4),
    };
  }).sort((a, b) => b.null_count - a.null_count || a.name.localeCompare(b.name));
  const withMissing = entries.filter(e => e.null_count > 0);
  let chart = null;
  if (withMissing.length) {
    const top = withMissing.slice(0, 20);
    const opt = axisOption('缺失率 Top 20（%）', '缺失率 %');
    opt.xAxis.data = top.map(e => e.name);
    opt.yAxis.min = 0; opt.yAxis.max = 100;
    opt.series = [{
      type: 'bar', name: '缺失率',
      data: top.map(e => round(e.null_ratio * 100, 2)),
      label: { show: true, position: 'top', formatter: '{c}%' },
    }];
    chart = { chart_type: 'bar', title: '缺失率 Top 20（%）', option: opt };
  }
  return {
    data: {
      rows: ctx.rows.length,
      columns: entries,
      columns_with_missing: withMissing.length,
      total_missing: entries.reduce((a, e) => a + e.null_count, 0),
      table: tableSpec(['字段', '类型', '缺失数', '缺失率'],
        entries.map(e => [e.name, e.dtype, e.null_count, (e.null_ratio * 100).toFixed(2) + '%'])),
    },
    chart,
  };
}

function runCorrelation(ctx) {
  const idxs = numericCols(ctx, ctx.params.columns || []);
  const cols = idxs.map(i => ctx.columns[i]);
  const matrix = idxs.map(i1 => idxs.map(i2 => {
    if (i1 === i2) return 1;
    const pairs = ctx.rows
      .map(r => [r[i1], r[i2]])
      .filter(p => typeof p[0] === 'number' && typeof p[1] === 'number');
    if (pairs.length < 3) return null;
    const n = pairs.length;
    const mx = pairs.reduce((a, p) => a + p[0], 0) / n;
    const my = pairs.reduce((a, p) => a + p[1], 0) / n;
    let sxy = 0, sxx = 0, syy = 0;
    for (const [x, y] of pairs) { sxy += (x - mx) * (y - my); sxx += (x - mx) ** 2; syy += (y - my) ** 2; }
    const denom = Math.sqrt(sxx * syy);
    return denom ? round(sxy / denom, 4) : null;
  }));
  const option = {
    title: { text: '相关系数矩阵（Pearson）', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { position: 'top' },
    grid: { left: 120, bottom: 100, top: 50, right: 120 },
    xAxis: { type: 'category', data: cols, axisLabel: { rotate: 45 } },
    yAxis: { type: 'category', data: cols },
    visualMap: {
      min: -1, max: 1, calculable: true, orient: 'horizontal',
      left: 'center', bottom: 0, inRange: {
        color: ['#313695', '#abd9e9', '#ffffbf', '#f46d43', '#a50026'],
      },
    },
    series: [{
      type: 'heatmap',
      data: matrix.flatMap((row, i) => row.map((v, j) => [j, i, v])),
      label: { show: true, formatter: p => (p.value[2] === null ? '-' : p.value[2]) },
    }],
  };
  return {
    data: {
      columns: cols, matrix, method: 'pearson', rows: ctx.rows.length,
      table: tableSpec(['字段', ...cols], cols.map((c, i) => [c, ...matrix[i]])),
    },
    chart: { chart_type: 'heatmap', title: '相关系数矩阵（Pearson）', option },
  };
}

function bucketKey(dateStr, bucket) {
  const s = String(dateStr).slice(0, 10).replace(/\//g, '-');
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (!m) return String(s);
  const [y, mo, d] = [m[1], m[2], m[3]];
  switch (bucket) {
    case 'day': return s;
    case 'week': {
      const dt = new Date(Date.UTC(+y, +mo - 1, +d));
      const dow = (dt.getUTCDay() + 6) % 7;
      dt.setUTCDate(dt.getUTCDate() - dow);
      return dt.toISOString().slice(0, 10);
    }
    case 'month': return y + '-' + mo;
    case 'quarter': return y + '-Q' + (Math.floor((+mo - 1) / 3) + 1);
    case 'year': return y;
    default: return s;
  }
}

function runTrend(ctx) {
  const dateIdx = requireColumn(ctx, ctx.params.date_column, 'date_column');
  const valIdx = ctx.params.value_column ? colIndexOf(ctx, ctx.params.value_column) : -1;
  const agg = (ctx.params.agg || 'sum').toLowerCase();
  const bucket = (ctx.params.bucket || 'month').toLowerCase();
  const groupIdx = ctx.params.group_by ? colIndexOf(ctx, ctx.params.group_by) : -1;
  const maxPoints = Math.min(Number(ctx.params.limit) || 200, ctx.maxTrendPoints);
  const seriesMap = new Map(); // group -> Map(bucket -> values[])
  for (const row of ctx.rows) {
    const dateVal = row[dateIdx];
    if (dateVal === null || dateVal === undefined) continue;
    const key = bucketKey(dateVal, bucket);
    let value = 1;
    if (agg !== 'count') {
      value = valIdx >= 0 ? row[valIdx] : null;
      if (typeof value !== 'number') continue;
    }
    const g = groupIdx >= 0 ? String(row[groupIdx] ?? '') : '全部';
    if (!seriesMap.has(g)) seriesMap.set(g, new Map());
    const b = seriesMap.get(g);
    if (!b.has(key)) b.set(key, []);
    b.get(key).push(value);
  }
  const buckets = [...new Set([...seriesMap.values()].flatMap(m => [...m.keys()]))].sort();
  const series = [];
  for (const [g, b] of seriesMap) {
    const values = buckets.map(k => {
      const vals = b.get(k) || [];
      if (!vals.length) return null;
      let out;
      if (agg === 'count') out = vals.length;
      else if (agg === 'sum') out = vals.reduce((a, x) => a + x, 0);
      else if (agg === 'avg') out = vals.reduce((a, x) => a + x, 0) / vals.length;
      else if (agg === 'min') out = Math.min(...vals);
      else out = Math.max(...vals);
      return round(out, 4);
    });
    series.push({ name: g, values });
  }
  const total = ctx.rows.length;
  const tableRows = buckets.map((k, bi) => [k, ...series.map(s => s.values[bi])]);
  const option = {
    title: { text: '趋势（按' + ({ day: '日', week: '周', month: '月', quarter: '季', year: '年' }[bucket] || bucket) + '聚合）', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'axis' },
    legend: { show: series.length > 1, top: 30 },
    grid: { left: 70, right: 30, top: 60, bottom: 60 },
    xAxis: { type: 'category', data: buckets },
    yAxis: { type: 'value' },
    series: series.map(s => ({
      name: s.name, type: 'line', data: s.values,
      connectNulls: true, showSymbol: buckets.length < 40,
    })),
  };
  if (buckets.length > maxPoints) {
    ctx.warnings.push(`时间点 ${buckets.length} 超过上限 ${maxPoints}，仅展示最近 ${maxPoints} 个`);
    const cut = buckets.length - maxPoints;
    option.xAxis.data = buckets.slice(cut);
    option.series = option.series.map(s => ({ ...s, data: s.values.slice(cut) }));
    tableRows.splice(0, cut);
  }
  return {
    data: {
      agg, bucket, buckets: option.xAxis.data,
      series: option.series.map(s => ({ name: s.name, values: s.data })),
      table: tableSpec(['时间', ...series.map(s => s.name)], tableRows),
    },
    chart: { chart_type: 'line', title: '趋势分析', option },
  };
}

function runGroup(ctx) {
  const gIdx = requireColumn(ctx, ctx.params.group_column, 'group_column');
  const vIdx = ctx.params.value_column ? colIndexOf(ctx, ctx.params.value_column) : -1;
  const agg = (ctx.params.agg || 'count').toLowerCase();
  const topN = Math.min(Number(ctx.params.top_n) || 20, ctx.maxGroups);
  const groups = new Map();
  for (const row of ctx.rows) {
    const key = String(row[gIdx] ?? '');
    if (agg === 'count') {
      groups.set(key, (groups.get(key) || 0) + 1);
    } else {
      const v = vIdx >= 0 ? row[vIdx] : null;
      if (typeof v !== 'number') continue;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(v);
    }
  }
  const aggVal = vals => {
    if (!vals || !vals.length) return null;
    let out;
    if (agg === 'sum') out = vals.reduce((a, b) => a + b, 0);
    else if (agg === 'avg') out = vals.reduce((a, b) => a + b, 0) / vals.length;
    else if (agg === 'min') out = Math.min(...vals);
    else if (agg === 'max') out = Math.max(...vals);
    else if (agg === 'median') {
      const s = vals.slice().sort((a, b) => a - b);
      out = s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
    } else out = vals.length;
    return round(out, 4);
  };
  let entries = [...groups.entries()].map(([k, vals]) => [k, agg === 'count' ? vals : aggVal(vals)]);
  entries.sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0) || a[0].localeCompare(b[0]));
  if (entries.length > topN) {
    ctx.warnings.push(`分组数 ${entries.length} 超过 ${topN}，仅展示数值最高的 ${topN} 组`);
    entries = entries.slice(0, topN);
  }
  const chartType = (ctx.params.chart_type || 'bar') === 'pie' ? 'pie' : 'bar';
  let option;
  if (chartType === 'pie') {
    option = {
      title: { text: '分组聚合（' + agg + '）', left: 'center', textStyle: { fontSize: 14 } },
      tooltip: { trigger: 'item' },
      legend: { orient: 'vertical', right: 10, top: 'center' },
      series: [{
        type: 'pie', radius: ['35%', '62%'], center: ['42%', '55%'],
        data: entries.map(([k, v]) => ({ name: k, value: v })),
        label: { formatter: '{b}: {d}%' },
      }],
    };
  } else {
    option = axisOption('分组聚合（' + agg + '）', agg);
    option.xAxis.data = entries.map(e => e[0]);
    option.xAxis.axisLabel = { rotate: Math.min(45, entries.length * 2) };
    option.series = [{
      type: 'bar', name: agg, data: entries.map(e => e[1]),
      label: { show: true, position: 'top', formatter: '{c}' },
    }];
  }
  return {
    data: {
      agg, group_column: ctx.params.group_column,
      items: entries.map(([k, v]) => ({ label: k, value: v })),
      table: tableSpec([ctx.params.group_column, agg], entries),
    },
    chart: { chart_type: chartType, title: '分组聚合（' + agg + '）', option },
  };
}

function runFunnel(ctx) {
  const sIdx = requireColumn(ctx, ctx.params.stage_column, 'stage_column');
  const vIdx = ctx.params.value_column ? colIndexOf(ctx, ctx.params.value_column) : -1;
  const stageList = Array.isArray(ctx.params.stages) ? ctx.params.stages.filter(Boolean) : [];
  const totals = new Map();
  for (const row of ctx.rows) {
    const key = String(row[sIdx] ?? '');
    const v = vIdx >= 0 ? row[vIdx] : 1;
    if (typeof v !== 'number') continue;
    totals.set(key, (totals.get(key) || 0) + v);
  }
  let stages = stageList.length ? stageList : [...totals.keys()];
  if (!stageList.length) stages.sort((a, b) => (totals.get(b) || 0) - (totals.get(a) || 0));
  const firstVal = totals.get(stages[0]) || 0;
  let prevVal = firstVal;
  const items = stages.map(stage => {
    const value = totals.get(stage) || 0;
    const item = {
      label: stage, value: round(value, 4),
      count: vIdx < 0 ? value : null,
      share: firstVal ? round(value / firstVal, 4) : null,
      rel_first: firstVal ? round(value / firstVal, 4) : null,
      rel_prev: prevVal ? round(value / prevVal, 4) : null,
    };
    prevVal = value || prevVal;
    return item;
  });
  const option = {
    title: { text: '转化漏斗', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'item', formatter: '{b}: {c}' },
    series: [{
      type: 'funnel', left: '12%', width: '70%', top: 50, bottom: 30,
      sort: 'descending', gap: 4,
      label: { show: true, formatter: '{b}: {c}' },
      data: items.map(it => ({ name: it.label, value: it.value })),
    }],
  };
  return {
    data: {
      stages, items, first_value: round(firstVal, 4),
      table: tableSpec(['阶段', '值', '占首环节', '较上一环节'],
        items.map(it => [it.label, it.value, it.rel_first, it.rel_prev])),
    },
    chart: { chart_type: 'funnel', title: '转化漏斗', option },
  };
}

function runAbTest(ctx) {
  const gIdx = requireColumn(ctx, ctx.params.group_column, 'group_column');
  const mIdx = requireColumn(ctx, ctx.params.metric_column, 'metric_column');
  const alpha = Number(ctx.params.alpha) || 0.05;
  const alternative = ctx.params.alternative || 'two-sided';
  const groupsMap = new Map();
  for (const row of ctx.rows) {
    const g = String(row[gIdx] ?? '');
    const v = row[mIdx];
    if (typeof v !== 'number') continue;
    if (!groupsMap.has(g)) groupsMap.set(g, []);
    groupsMap.get(g).push(v);
  }
  const names = [...groupsMap.keys()];
  if (names.length !== 2) {
    throw ok400('invalid_params', '分组列必须恰好有 2 个取值，当前: ' + names.join(', '),
      '筛选数据或更换分组列');
  }
  let a = groupsMap.get(ctx.params.baseline || names[0]);
  let b = groupsMap.get(names.find(n => n !== (ctx.params.baseline || names[0])));
  if (!a || !b) throw ok400('invalid_params', '对照组取值不存在', '检查 baseline 参数');
  const stats = vals => {
    const n = vals.length;
    const mean = vals.reduce((x, y) => x + y, 0) / n;
    const isBinary = vals.every(v => v === 0 || v === 1);
    return { n, mean: round(mean, 6), std: round(Math.sqrt(vals.reduce((s, v) => s + (v - mean) ** 2, 0) / Math.max(1, n - 1)), 6), isBinary };
  };
  const sa = stats(a), sb = stats(b);
  let pValue, method, effect;
  if (sa.isBinary && sb.isBinary) {
    method = '两比例 z 检验';
    const pPool = (a.reduce((x, y) => x + y, 0) + b.reduce((x, y) => x + y, 0)) / (sa.n + sb.n);
    const se = Math.sqrt(pPool * (1 - pPool) * (1 / sa.n + 1 / sb.n)) || 1e-12;
    const z = (sb.mean - sa.mean) / se;
    pValue = twoSidedP(z, alternative);
    effect = round(sb.mean - sa.mean, 6);
  } else {
    method = 'Welch t 检验';
    const va = sa.std ** 2, vb = sb.std ** 2;
    const se = Math.sqrt(va / sa.n + vb / sb.n) || 1e-12;
    const t = (sb.mean - sa.mean) / se;
    // 大样本正态近似（教学演示）
    pValue = twoSidedP(t, alternative);
    ctx.warnings.push('p 值基于正态近似（演示引擎未内置精确 t 分布），大样本下可用');
    effect = round(sb.mean - sa.mean, 6);
  }
  const seDiff = Math.sqrt(sa.std ** 2 / sa.n + sb.std ** 2 / sb.n) || 1e-12;
  const zCrit = 1.96;
  const ci = [round(effect - zCrit * seDiff, 6), round(effect + zCrit * seDiff, 6)];
  const significant = pValue !== null && pValue < alpha;
  const option = axisOption('两组均值对比', ctx.params.metric_column);
  option.xAxis.data = ['对照组', '实验组'];
  option.series = [{ type: 'bar', data: [sa.mean, sb.mean], label: { show: true, position: 'top' } }];
  return {
    data: {
      method, control: { name: '对照组', ...sa }, treatment: { name: '实验组', ...sb },
      diff: effect, p_value: pValue === null ? null : round(pValue, 6),
      alpha, alternative, significant, ci,
      table: tableSpec(['组别', '样本量', '均值', '标准差'], [
        ['对照组', sa.n, sa.mean, sa.std], ['实验组', sb.n, sb.mean, sb.std]]),
    },
    chart: { chart_type: 'bar', title: 'A/B 两组均值对比', option },
  };
}

function twoSidedP(z, alternative) {
  if (alternative === 'greater') return round(normSf(z), 6);
  if (alternative === 'less') return round(normSf(-z), 6);
  return round(2 * normSf(Math.abs(z)), 6);
}

const MODULES = {
  describe: {
    name: 'describe', label: '描述统计',
    description: '数值列均值/标准差/分位，分类列唯一值与 Top 值。',
    params: [
      _meta('columns', '列（留空=全部）', 'columns', { column_types: ['any'], help: '可多选；不选则取前 50 列' }),
      _meta('top_n', '分类 Top N', 'number', { default: 5 }),
    ],
    run: runDescribe,
  },
  missing: {
    name: 'missing', label: '缺失分析',
    description: '逐列缺失数与缺失率，附缺失率 Top 20 柱状图。',
    params: [_meta('columns', '列（留空=全部）', 'columns', { column_types: ['any'] })],
    run: runMissing,
  },
  correlation: {
    name: 'correlation', label: '相关性',
    description: '数值列 Pearson 相关矩阵（最多 12 列）。',
    params: [_meta('columns', '数值列（留空=全部数值列）', 'columns', { column_types: ['numeric'] })],
    run: runCorrelation,
  },
  trend: {
    name: 'trend', label: '趋势分析',
    description: '按日/周/月/季/年聚合时间序列，可分组为多条折线。',
    params: [
      _meta('date_column', '日期列', 'column', { required: true, column_types: ['date'] }),
      _meta('value_column', '数值列（count 可留空）', 'column', { column_types: ['numeric'] }),
      _meta('agg', '聚合方式', 'enum', { default: 'sum', options: ['sum', 'avg', 'count', 'min', 'max'] }),
      _meta('bucket', '时间粒度', 'enum', { default: 'month', options: ['day', 'week', 'month', 'quarter', 'year'] }),
      _meta('group_by', '分组列（可选）', 'column', { column_types: ['any'] }),
      _meta('limit', '最大时间点', 'number', { default: 200 }),
    ],
    run: runTrend,
  },
  group: {
    name: 'group', label: '分组聚合',
    description: '按分类列聚合计数/求和/均值等，支持柱状图与饼图。',
    params: [
      _meta('group_column', '分组列', 'column', { required: true, column_types: ['any'] }),
      _meta('value_column', '数值列（count 可留空）', 'column', { column_types: ['numeric'] }),
      _meta('agg', '聚合方式', 'enum', { default: 'count', options: ['count', 'sum', 'avg', 'min', 'max', 'median'] }),
      _meta('top_n', 'Top N', 'number', { default: 20 }),
      _meta('chart_type', '图表', 'enum', { default: 'bar', options: ['bar', 'pie'] }),
    ],
    run: runGroup,
  },
  funnel: {
    name: 'funnel', label: '漏斗分析',
    description: '按阶段列计算环节值与相对首/上一环节转化率。',
    params: [
      _meta('stage_column', '阶段列', 'column', { required: true, column_types: ['any'] }),
      _meta('stages', '阶段顺序（逗号分隔，可选）', 'string', { split: true, help: '留空则按数值降序' }),
      _meta('value_column', '数值列（留空=计数）', 'column', { column_types: ['numeric'] }),
    ],
    run: runFunnel,
  },
  ab_test: {
    name: 'ab_test', label: 'A/B 测试',
    description: '两组均值 Welch t 检验或两比例 z 检验，输出效应量、p 值与置信区间。',
    params: [
      _meta('group_column', '分组列（恰好 2 组）', 'column', { required: true, column_types: ['any'] }),
      _meta('metric_column', '指标列（数值/0-1）', 'column', { required: true, column_types: ['numeric'] }),
      _meta('baseline', '对照组取值（可选）', 'string'),
      _meta('alpha', '显著性水平', 'number', { default: 0.05 }),
      _meta('alternative', '备择假设', 'enum', { default: 'two-sided', options: ['two-sided', 'greater', 'less'] }),
    ],
    run: runAbTest,
  },
};

// ---------- 服务 ----------

function validateParams(mod, params) {
  const out = {};
  for (const meta of mod.params) {
    let v = params ? params[meta.name] : undefined;
    if (v === undefined || v === null || v === '') {
      if (meta.required) {
        throw ok400('invalid_params', '缺少必填参数: ' + meta.name, '对照 /api/analysis/modules 修正');
      }
      v = meta.default !== undefined ? meta.default : (meta.kind === 'columns' ? [] : null);
    }
    if (meta.kind === 'number') v = Number(v);
    if (meta.kind === 'columns') v = Array.isArray(v) ? v : String(v).split(',').map(s => s.trim()).filter(Boolean);
    if (meta.kind === 'string' && meta.split && typeof v === 'string') {
      v = String(v).split(/[,，]/).map(s => s.trim()).filter(Boolean);
    }
    if (meta.kind === 'enum' && meta.options && !meta.options.includes(v)) {
      throw ok400('invalid_params', '参数 ' + meta.name + ' 取值非法: ' + v,
        '可选: ' + meta.options.join(', '));
    }
    out[meta.name] = v;
  }
  return out;
}

function detectColType(values) {
  let isNum = true;
  let seen = 0;
  for (const v of values) {
    if (v === null || v === undefined || v === '') continue;
    seen++;
    if (typeof v !== 'number') { isNum = false; break; }
  }
  if (!seen) return 'string';
  return isNum ? 'numeric' : 'string';
}

function runModule(ctx, module, datasetId, params, version) {
  const started = Date.now();
  const spec = MODULES[module];
  if (!spec) {
    throw ok400('module_not_found', '未知分析模块: ' + module,
      '可用模块: ' + Object.keys(MODULES).join(', '));
  }
  const payload = ctx.datasets.getVersionPayload(datasetId, version);
  if (!payload) throw ok400('dataset_not_found', '数据集不存在: ' + datasetId, '先调用 dataset_list 查看可用数据集');
  const warnings = [];
  const actx = {
    columns: payload.data.columns,
    rows: payload.data.rows,
    dtypes: payload.data.columns.map((_, ci) =>
      detectColType(payload.data.rows.map(r => r[ci]))),
    params: validateParams(spec, params || {}),
    maxGroups: 60, maxTrendPoints: 400, warnings,
  };
  const outcome = spec.run(actx);
  const elapsed = Date.now() - started;
  const manifest = payload.manifest;
  const resultHash = payloadHash({
    module, params: actx.params, dataset_sha256: payload.sha256, data: outcome.data,
  });
  let chartSpec = null;
  if (outcome.chart) {
    const chartPayload = {
      chart_type: outcome.chart.chart_type, title: outcome.chart.title,
      option: outcome.chart.option, dataset_id: datasetId,
      dataset_version: payload.version, dataset_sha256: payload.sha256,
      module, result_hash: resultHash,
    };
    chartSpec = { ...chartPayload, spec_hash: payloadHash(chartPayload), created_at: nowCST() };
  }
  return {
    ok: true,
    module,
    label: spec.label,
    dataset: {
      dataset_id: datasetId, name: payload.name, version: payload.version,
      sha256: payload.sha256, table_name: payload.table_name,
      rows: manifest.rows, columns: manifest.columns,
    },
    params: actx.params,
    data: outcome.data,
    warnings,
    result_hash: resultHash,
    elapsed_ms: elapsed,
    chart: chartSpec,
    generated_at: nowCST(),
  };
}

function api(ctx) {
  return {
    modules() {
      const list = Object.values(MODULES).map(m => ({
        name: m.name, label: m.label, description: m.description, params: m.params,
      }));
      return { modules: list, count: list.length, disclaimer: ctx.DISCLAIMER };
    },
    run(body) {
      return runModule(ctx, body.module, body.dataset_id, body.params, body.version);
    },
  };
}

module.exports = { MODULES, api, runModule, tableSpec };
