'use strict';
/* M2 数据集：CSV 解析 / 类型推断 / 导入 / 列表 / 画像 / 版本。 */
const { DISCLAIMER, nowCST, sha256Text, HttpError, ok400 } = require('./util');

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;   // 10MB
const MAX_ROWS = 50000;
const MAX_COLS = 200;

// RFC4180 风格 CSV 解析（支持引号/逗号/CRLF）
function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = '';
  let inQuotes = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (inQuotes) {
      if (c === '"') {
        if (text[i + 1] === '"') { field += '"'; i++; }
        else inQuotes = false;
      } else field += c;
    } else if (c === '"') {
      inQuotes = true;
    } else if (c === ',') {
      row.push(field); field = '';
    } else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(field); field = '';
      if (row.length > 1 || row[0] !== '') rows.push(row);
      row = [];
      if (rows.length > MAX_ROWS + 1) break;
    } else {
      field += c;
    }
  }
  if (field !== '' || row.length) { row.push(field); rows.push(row); }
  return rows;
}

function detectType(values) {
  let isNum = true, isDate = true, seen = 0;
  for (const v of values) {
    if (v === '' || v === null || v === undefined) continue;
    seen++;
    const s = String(v).trim();
    if (isNum && (s === '' || !/^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/.test(s))) isNum = false;
    if (isDate && !/^\d{4}[-/]\d{1,2}[-/]\d{1,2}([ T]\d{2}:\d{2}(:\d{2})?)?$/.test(s)) isDate = false;
    if (!isNum && !isDate) break;
  }
  if (!seen) return 'string';
  if (isDate) return 'date';
  if (isNum) return 'numeric';
  return 'string';
}

function coerce(value, dtype) {
  if (value === '' || value === null || value === undefined) return null;
  if (dtype === 'numeric') {
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }
  return String(value);
}

class Datasets {
  constructor(store) {
    this.store = store; // Store 实例（state.datasets）
  }

  _all() { return this.store.state.datasets; }

  list() {
    return this._all().map(d => ({
      dataset_id: d.dataset_id, name: d.name, table_name: d.table_name,
      version: d.versions[d.versions.length - 1].version,
      rows: d.versions[d.versions.length - 1].rows,
      columns: d.versions[d.versions.length - 1].columns,
      sha256: d.versions[d.versions.length - 1].sha256,
      source: d.source, created_at: d.created_at,
    }));
  }

  getMeta(id) {
    const d = this._all().find(x => x.dataset_id === id);
    return d || null;
  }

  getVersionPayload(id, version) {
    const d = this._all().find(x => x.dataset_id === id);
    if (!d) return null;
    const latest = d.versions[d.versions.length - 1];
    if (version && Number(version) !== latest.version) {
      throw ok400('version_not_available',
        '数据集版本不存在或演示环境仅保留最新版本数据',
        '当前可用版本: v' + latest.version);
    }
    return {
      dataset_id: id, name: d.name, table_name: d.table_name,
      version: latest.version, sha256: latest.sha256,
      manifest: { rows: latest.rows, columns: latest.columns },
      data: d.data,
    };
  }

  importCsv(filename, csvText) {
    if (Buffer.byteLength(csvText, 'utf8') > MAX_UPLOAD_BYTES) {
      throw new HttpError(413, {
        code: 'dataset_limit',
        message: '文件超过上传限额（10MB），请拆分或压缩列后重试',
        hint: '单文件上限 10MB；可先裁剪列或拆分文件',
      });
    }
    const table = parseCsv(csvText);
    if (table.length < 2) {
      throw ok400('empty_csv', 'CSV 为空或缺少数据行', '首行为表头，其后至少 1 行数据');
    }
    if (table[0].length > MAX_COLS) {
      throw new HttpError(413, {
        code: 'dataset_limit',
        message: '列数超过限额（' + MAX_COLS + ' 列），请精简后重试',
        hint: '裁剪无关列后重新上传',
      });
    }
    const columns = table[0].map(c => String(c).trim() || 'col');
    const rows = table.slice(1).filter(r => r.some(v => v !== ''));
    if (rows.length > MAX_ROWS) {
      throw new HttpError(413, {
        code: 'dataset_limit',
        message: '行数超过演示限额（' + MAX_ROWS + ' 行），请拆分文件',
        hint: '按时间或分组拆分后分批上传',
      });
    }
    const dtypes = columns.map((_, ci) =>
      detectType(rows.map(r => (r[ci] === undefined ? '' : r[ci]))));
    const data = {
      columns,
      rows: rows.map(r => columns.map((_, ci) =>
        coerce(r[ci] === undefined ? '' : r[ci], dtypes[ci]))),
    };
    const sha = 'sha256:' + sha256Text(filename + '#' + rows.length + '#' + data.rows[0].join(','));
    const base = String(filename || 'upload.csv').replace(/\.[^.]+$/, '') || 'upload';
    let name = '上传·' + base;
    const dup = this._all().find(d => d.name === name);
    let datasetId, version = 1;
    if (dup) {
      datasetId = dup.dataset_id;
      version = dup.versions[dup.versions.length - 1].version + 1;
      dup.versions.push({ version, sha256: sha, rows: rows.length, columns: columns.length, created_at: nowCST() });
      dup.data = data;
    } else {
      datasetId = 'ds_' + sha256Text(filename + Date.now()).slice(0, 10);
      this._all().push({
        dataset_id: datasetId, name, table_name: base.replace(/[^\w\u4e00-\u9fa5]/g, '_').toLowerCase(),
        source: 'upload', created_at: nowCST(),
        versions: [{ version: 1, sha256: sha, rows: rows.length, columns: columns.length, created_at: nowCST() }],
        data,
      });
    }
    return {
      ok: true, dataset_id: datasetId, name,
      table_name: (dup ? dup.table_name : base.replace(/[^\w\u4e00-\u9fa5]/g, '_').toLowerCase()),
      version, rows: rows.length, columns: columns.length, sha256: sha,
      warnings: [],
    };
  }

  versions(id) {
    const d = this.getMeta(id);
    if (!d) return null;
    return d.versions.map(v => ({
      version: v.version, sha256: v.sha256, created_at: v.created_at,
      rows: v.rows, columns: v.columns,
    }));
  }

  profile(id) {
    const d = this.getMeta(id);
    if (!d) return null;
    const latest = d.versions[d.versions.length - 1];
    const cols = d.data.columns;
    const rows = d.data.rows;
    const MAX_PROFILE_COLS = 60;
    const profiled = [];
    const truncated = [];
    cols.forEach((name, ci) => {
      if (profiled.length >= MAX_PROFILE_COLS) { truncated.push(name); return; }
      const values = rows.map(r => r[ci]).filter(v => v !== null);
      const dtype = detectType(rows.map(r => r[ci] === null ? '' : String(r[ci])));
      const distinct = new Set(values.map(String)).size;
      const numeric = values.filter(v => typeof v === 'number');
      let min = null, p50 = null, max = null;
      if (numeric.length) {
        const s = numeric.slice().sort((a, b) => a - b);
        min = s[0]; max = s[s.length - 1];
        p50 = s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
        min = Math.round(min * 1e4) / 1e4;
        p50 = Math.round(p50 * 1e4) / 1e4;
        max = Math.round(max * 1e4) / 1e4;
      }
      profiled.push({
        name, dtype,
        null_count: rows.length - values.length,
        null_ratio: Math.round((rows.length - values.length) / rows.length * 10000) / 10000,
        distinct_count: distinct, min, p50, max,
      });
    });
    return {
      dataset: {
        dataset_id: d.dataset_id, name: d.name, table_name: d.table_name,
        version: latest.version, rows: latest.rows, columns: latest.columns,
        sha256: latest.sha256,
      },
      rows: latest.rows, columns: latest.columns,
      profiled_columns: profiled.length,
      truncated_columns: truncated.length,
      profile: profiled,
    };
  }

  tableNames() {
    return this._all().map(d => d.table_name);
  }

  // SQL 引擎用：table_name -> {columns, rows}
  tablesMap() {
    const m = {};
    for (const d of this._all()) m[d.table_name] = d.data;
    return m;
  }
}

function api(ctx) {
  const datasets = ctx.datasets;
  return {
    list() {
      const items = datasets.list();
      return { datasets: items, count: items.length, disclaimer: DISCLAIMER };
    },
    upload(filename, csvText) {
      return { ...datasets.importCsv(filename, csvText), disclaimer: DISCLAIMER };
    },
    detail(id) {
      const d = datasets.getMeta(id);
      if (!d) throw new HttpError(404, '数据集不存在: ' + id);
      const latest = d.versions[d.versions.length - 1];
      return {
        dataset: {
          dataset_id: d.dataset_id, name: d.name, table_name: d.table_name,
          version: latest.version, rows: latest.rows, columns: latest.columns,
          sha256: latest.sha256, source: d.source, created_at: d.created_at,
        },
        disclaimer: DISCLAIMER,
      };
    },
    versions(id) {
      const rows = datasets.versions(id);
      if (!rows) throw new HttpError(404, '数据集不存在: ' + id);
      return { versions: rows, disclaimer: DISCLAIMER };
    },
    profile(id) {
      const result = datasets.profile(id);
      if (!result) throw new HttpError(404, '数据集不存在: ' + id);
      return { ...result, disclaimer: DISCLAIMER };
    },
  };
}

module.exports = { Datasets, api, parseCsv, detectType };
