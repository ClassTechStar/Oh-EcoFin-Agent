'use strict';
/* M1 标的目录：检索 / 统计 / 详情（内存演示数据）。 */
const { DISCLAIMER, HttpError } = require('./util');

class Catalog {
  constructor(seed) {
    this.instruments = seed.instruments;
    this.aliases = seed.aliases;
    this.snapshots = seed.snapshots;
  }

  search(params) {
    const q = (params.query || '').trim().toLowerCase();
    const symbol = (params.symbol || '').trim();
    const assetClass = params.asset_class || '';
    const exchange = params.exchange || '';
    const industry = params.industry || '';
    const country = params.country || '';
    const listingStatus = params.listing_status || 'active';
    let rows = this.instruments.slice();

    const aliasBy = new Map();
    for (const a of this.aliases) {
      if (!aliasBy.has(a.instrument_id)) aliasBy.set(a.instrument_id, []);
      aliasBy.get(a.instrument_id).push(a.alias.toLowerCase());
    }

    rows = rows.filter(it => {
      if (listingStatus && it.listing_status !== listingStatus) return false;
      if (assetClass && it.asset_class !== assetClass) return false;
      if (exchange && it.exchange !== exchange) return false;
      if (industry && it.industry !== industry) return false;
      if (country && it.country !== country) return false;
      if (symbol && !it.symbol.includes(symbol)) return false;
      if (q) {
        const inAlias = (aliasBy.get(it.instrument_id) || [])
          .some(a => a.includes(q));
        if (!it.symbol.toLowerCase().includes(q) &&
            !it.name.toLowerCase().includes(q) && !inAlias) return false;
      }
      return true;
    });

    const total = rows.length;
    // 排序：is_primary DESC, symbol（有查询词时名称精确匹配优先）
    rows.sort((a, b) => {
      if (q) {
        const sa = a.name.toLowerCase() === q ? 0 : (a.symbol.toLowerCase() === q ? 0 : 1);
        const sb = b.name.toLowerCase() === q ? 0 : (b.symbol.toLowerCase() === q ? 0 : 1);
        if (sa !== sb) return sa - sb;
      }
      if (b.is_primary !== a.is_primary) return b.is_primary - a.is_primary;
      return a.symbol.localeCompare(b.symbol);
    });
    const limit = Math.min(Math.max(params.limit || 50, 1), 200);
    const offset = Math.max(params.offset || 0, 0);
    const items = rows.slice(offset, offset + limit).map(it => ({ ...it }));
    return { items, total, limit, offset };
  }

  stats() {
    const groupBy = (key, filterEmpty) => {
      const m = new Map();
      for (const it of this.instruments) {
        const v = it[key];
        if (filterEmpty && !v) continue;
        m.set(v, (m.get(v) || 0) + 1);
      }
      return [...m.entries()].map(([k, count]) => {
        const o = { count };
        o[key] = k;
        return o;
      }).sort((a, b) => b.count - a.count);
    };
    return {
      total: this.instruments.length,
      by_asset_class: groupBy('asset_class', false),
      by_exchange: groupBy('exchange', true).slice(0, 10),
      by_country: groupBy('country', true).slice(0, 10),
      by_listing_status: groupBy('listing_status', false),
    };
  }

  get(instrumentId) {
    return this.instruments.find(it => it.instrument_id === instrumentId) || null;
  }

  aliasesFor(instrumentId) {
    return this.aliases.filter(a => a.instrument_id === instrumentId)
      .map(a => ({ alias: a.alias, alias_type: a.alias_type }));
  }

  count() { return this.instruments.length; }

  listSnapshots(limit) { return this.snapshots.slice(0, limit || 5); }

  // 演示环境不支持本地路径导入
  importLocal(_path) {
    throw new HttpError(400, {
      code: 'catalog_import_unavailable',
      message: '演示部署环境不支持本地 FinanceDatabase 路径导入',
      hint: '服务器端内置演示目录（' + this.instruments.length + ' 条标的），可直接使用检索与统计',
    });
  }
}

function api(ctx) {
  const catalog = ctx.catalog;
  return {
    search(q) { return { ...catalog.search(q), disclaimer: DISCLAIMER }; },
    stats() { return { ...catalog.stats(), snapshots: catalog.listSnapshots(20), disclaimer: DISCLAIMER }; },
    instrument(id) {
      const item = catalog.get(id);
      if (!item) throw new HttpError(404, '标的不存在: ' + id);
      return { instrument: item, aliases: catalog.aliasesFor(id), disclaimer: DISCLAIMER };
    },
    importLocal(req) { return catalog.importLocal(req.path); },
  };
}

module.exports = { Catalog, api };
