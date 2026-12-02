'use strict';
/* 演示种子数据：确定性生成 A 股样例标的 / 日线 / 演示数据集 / 决策记录。
 * 全部数据为合成行情，仅用于教学演示。 */
const { mulberry32, hashCode, sha256Text, nowCST, round } = require('./util');

// 精选样例标的（代码/名称/行业均为真实公开信息；行情为合成数据）
const SEED_INSTRUMENTS = [
  ['600519', '贵州茅台', '白酒', '消费', 'SSE'], ['000858', '五粮液', '白酒', '消费', 'SZSE'],
  ['000568', '泸州老窖', '白酒', '消费', 'SZSE'], ['603288', '海天味业', '调味品', '消费', 'SSE'],
  ['600887', '伊利股份', '乳制品', '消费', 'SSE'], ['603195', '公牛集团', '民用电工', '制造', 'SSE'],
  ['000333', '美的集团', '家电', '制造', 'SZSE'], ['000651', '格力电器', '家电', '制造', 'SZSE'],
  ['600690', '海尔智家', '家电', '制造', 'SSE'], ['601899', '紫金矿业', '有色金属', '材料', 'SSE'],
  ['603993', '洛阳钼业', '有色金属', '材料', 'SSE'], ['600030', '中信证券', '证券', '金融', 'SSE'],
  ['601318', '中国平安', '保险', '金融', 'SSE'], ['600036', '招商银行', '银行', '金融', 'SSE'],
  ['601166', '兴业银行', '银行', '金融', 'SSE'], ['601088', '中国神华', '煤炭', '能源', 'SSE'],
  ['601857', '中国石油', '石油石化', '能源', 'SSE'], ['600938', '中国海油', '石油石化', '能源', 'SSE'],
  ['600900', '长江电力', '水电', '公用', 'SSE'], ['601012', '隆基绿能', '光伏', '新能源', 'SSE'],
  ['300750', '宁德时代', '动力电池', '新能源', 'SZSE'], ['002594', '比亚迪', '新能源汽车', '新能源', 'SZSE'],
  ['300274', '阳光电源', '光伏逆变器', '新能源', 'SZSE'], ['002415', '海康威视', '安防', '科技', 'SZSE'],
  ['000100', 'TCL科技', '面板', '科技', 'SZSE'], ['603501', '韦尔股份', '半导体', '科技', 'SSE'],
  ['688981', '中芯国际', '半导体', '科技', 'SSE'], ['688041', '海光信息', '芯片', '科技', 'SSE'],
  ['600745', '闻泰科技', '半导体', '科技', 'SSE'], ['600584', '长电科技', '封测', '科技', 'SSE'],
  ['601728', '中国电信', '电信运营', '通信', 'SSE'], ['600941', '中国移动', '电信运营', '通信', 'SSE'],
  ['601988', '中国银行', '银行', '金融', 'SSE'], ['600000', '浦发银行', '银行', '金融', 'SSE'],
  ['600276', '恒瑞医药', '创新药', '医药', 'SSE'], ['300760', '迈瑞医疗', '医疗器械', '医药', 'SZSE'],
  ['603259', '药明康德', 'CXO', '医药', 'SSE'], ['600196', '复星医药', '医药', '医药', 'SSE'],
  ['601888', '中国中免', '免税', '消费', 'SSE'], ['600809', '山西汾酒', '白酒', '消费', 'SSE'],
  ['510300', '沪深300ETF', '宽基指数', '基金', 'SSE'], ['510050', '上证50ETF', '宽基指数', '基金', 'SSE'],
  ['159915', '创业板ETF', '宽基指数', '基金', 'SZSE'], ['512480', '半导体ETF', '行业指数', '基金', 'SSE'],
  ['000001', '平安银行', '银行', '金融', 'SZSE'], ['600016', '民生银行', '银行', '金融', 'SSE'],
  ['601398', '工商银行', '银行', '金融', 'SSE'], ['601939', '建设银行', '银行', '金融', 'SSE'],
];

const BARS_DAYS = 240;

// 知名标的价位映射（元，演示口径，接近真实价位的量级）
const PRICE_HINTS = {
  '600519': 1520, '000858': 128, '000568': 105, '603288': 38,
  '600887': 29, '000333': 74, '000651': 42, '601318': 56,
  '600036': 41, '300750': 262, '002594': 95, '688981': 92,
  '600941': 172, '601888': 62, '600900': 28, '601012': 16,
  '510300': 4.2, '510050': 2.9, '159915': 2.1, '512480': 1.1,
};

function genBars(symbol) {
  const rand = mulberry32(hashCode(symbol) + 42);
  // 基础价格：优先使用价位映射，否则按代码哈希映射到合理区间
  const basePrice = PRICE_HINTS[symbol] || (8 + (hashCode(symbol) % 3800) / 12);
  const drift = (rand() - 0.45) * 0.0009;
  const vol = 0.012 + rand() * 0.014;
  const bars = [];
  let price = basePrice;
  // 日期：以 2026-11-27 为最后一个交易日，向前生成 BARS_DAYS 个自然日（跳过周末）
  const dates = [];
  const end = new Date(Date.UTC(2026, 10, 27));
  const d = new Date(end);
  while (dates.length < BARS_DAYS) {
    const dow = d.getUTCDay();
    if (dow !== 0 && dow !== 6) dates.push(d.toISOString().slice(0, 10));
    d.setUTCDate(d.getUTCDate() - 1);
  }
  dates.reverse();
  for (const date of dates) {
    const ret = drift + (rand() - 0.5) * 2 * vol;
    const open = price * (1 + (rand() - 0.5) * 0.008);
    price = Math.max(1.5, price * (1 + ret));
    const high = Math.max(open, price) * (1 + rand() * 0.012);
    const low = Math.min(open, price) * (1 - rand() * 0.012);
    const volume = Math.round((80 + rand() * 420) * 10000 * (basePrice < 30 ? 3 : 1));
    const amount = Math.round(volume * price);
    const prev = bars.length ? bars[bars.length - 1].close : price / (1 + ret);
    bars.push({
      date,
      open: round(open, 2), close: round(price, 2), high: round(high, 2),
      low: round(low, 2), volume, amount,
      pct_chg: round((price / prev - 1) * 100, 2),
    });
  }
  return bars;
}

function buildSeed() {
  const instruments = [];
  const aliases = [];
  const bars = {};
  for (const [symbol, name, industry, sector, exchange] of SEED_INSTRUMENTS) {
    const assetClass = name.endsWith('ETF') ? 'fund' : 'equity';
    instruments.push({
      instrument_id: 'CN:' + symbol,
      symbol,
      exchange,
      asset_class: assetClass,
      name,
      currency: 'CNY',
      sector,
      industry,
      country: 'CN',
      listing_status: 'active',
      is_primary: 1,
      valid_from: '2026-01-01',
      valid_to: null,
      source: 'demo_seed',
      source_version: 'demo-v1',
    });
    aliases.push({ instrument_id: 'CN:' + symbol, alias: name, alias_type: 'name' });
    bars[symbol] = genBars(symbol);
  }

  // 演示数据集 1：贵州茅台日线
  const mtBars = bars['600519'];
  const ds1Columns = ['date', 'open', 'close', 'high', 'low', 'volume', 'amount', 'pct_chg'];
  const ds1Rows = mtBars.map(b => [b.date, b.open, b.close, b.high, b.low, b.volume, b.amount, b.pct_chg]);

  // 演示数据集 2：转化漏斗与 A/B 实验（两用）
  const rand = mulberry32(20261127);
  const stages = ['曝光', '点击', '加购', '下单', '支付'];
  const groups = ['对照组', '实验组'];
  const ds2Columns = ['stage', 'group', 'visitors', 'conversions', 'spend'];
  const ds2Rows = [];
  const base = [52000, 18600, 6200, 3100, 2450];
  for (const g of groups) {
    const lift = g === '实验组' ? 1.08 : 1.0;
    for (let i = 0; i < stages.length; i++) {
      const visitors = Math.round(base[i] * lift * (0.96 + rand() * 0.08));
      const conversions = Math.round(visitors * (0.18 + rand() * 0.30));
      const spend = Math.round(visitors * (0.4 + rand() * 0.8));
      ds2Rows.push([stages[i], g, visitors, conversions, spend]);
    }
  }

  const mkDataset = (datasetId, name, tableName, columns, rows) => {
    const sha = 'sha256:' + sha256Text(tableName + '#' + rows.length + '#' + rows[0].join(','));
    return {
      dataset_id: datasetId, name, table_name: tableName,
      source: 'demo_seed', created_at: nowCST(),
      versions: [{ version: 1, sha256: sha, rows: rows.length, columns: columns.length, created_at: nowCST() }],
      data: { columns, rows },
    };
  };

  const datasets = [
    mkDataset('ds_demo_moutai_daily', '演示·贵州茅台日线', 'demo_moutai_daily', ds1Columns, ds1Rows),
    mkDataset('ds_demo_funnel_ab', '演示·转化漏斗与A/B实验', 'demo_funnel_ab', ds2Columns, ds2Rows),
  ];

  // 决策记录（演示）
  const decisions = [
    {
      id: 'dec_demo_1', symbol: '600519', verdict: 'bullish',
      thesis_digest: '合成数据演示：高端白酒需求韧性叠加提价预期，多头论据占优。',
      data_as_of: '2026-11-27', horizon_days: 5, settled: 0, settled_at: null,
      reflection: null, created_at: '2026-11-26 10:00:00',
    },
    {
      id: 'dec_demo_2', symbol: '000001', verdict: 'bearish',
      thesis_digest: '合成数据演示：息差承压与资产质量担忧，空头论据占优。',
      data_as_of: '2026-11-20', horizon_days: 5, settled: 1,
      settled_at: '2026-11-27 09:30:00',
      reflection: '5 日后下跌 1.8%，方向判断正确；幅度偏保守。',
      created_at: '2026-11-19 14:00:00',
    },
  ];

  const snapshots = [{
    id: 'snap_demo_v1', source: 'demo_seed', source_version: 'demo-v1',
    sha256: 'sha256:' + sha256Text('demo-catalog-' + instruments.length),
    rows: instruments.length,
    path: 'builtin://demo_seed',
    imported_at: nowCST(),
  }];

  return { instruments, aliases, bars, datasets, decisions, snapshots };
}

module.exports = { buildSeed, SEED_INSTRUMENTS };
