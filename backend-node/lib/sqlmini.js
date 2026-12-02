'use strict';
/* M3 只读 SQL：Guard（仅 SELECT/WITH 白名单 + 危险关键字拒绝）
 * + 迷你 SELECT 引擎（WHERE / GROUP BY 聚合 / ORDER BY / LIMIT）。
 * 演示环境以内置解析器替代 DuckDB，保证零依赖与安全边界。 */
const { sha256Text, payloadHash, ok400 } = require('./util');

const FORBIDDEN = /\b(ATTACH|DETACH|COPY|INSTALL|LOAD|PRAGMA|CALL|EXPORT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|GRANT|REVOKE|VACUUM|SET|BEGIN|COMMIT|ROLLBACK)\b/i;

const AGG_RE = /^(COUNT|SUM|AVG|MIN|MAX|MEDIAN)\s*\(\s*(\*|[a-zA-Z_][\w]*)\s*\)$/i;

function guardFail(code, message, hint) { throw ok400(code, message, hint); }

function tokenizeWhere(cond) {
  // 顶层 OR → AND → 比较式
  return splitTop(cond, /\s+OR\s+/i).map(orPart =>
    splitTop(orPart, /\s+AND\s+/i).map(parseCompare));
}

function splitTop(text, re) {
  // 简单切分（不含括号嵌套支持——演示引擎）
  return text.split(re).map(s => s.trim()).filter(Boolean);
}

function parseCompare(expr) {
  const like = /^([\w]+)\s+(NOT\s+)?LIKE\s+'(.*)'$/i.exec(expr);
  if (like) {
    return { col: like[1], op: like[2] ? 'NOT_LIKE' : 'LIKE', value: like[3] };
  }
  const inM = /^([\w]+)\s+(NOT\s+)?IN\s*\((.*)\)$/i.exec(expr);
  if (inM) {
    const values = inM[3].split(',').map(s => parseValue(s.trim()));
    return { col: inM[1], op: inM[2] ? 'NOT_IN' : 'IN', value: values };
  }
  const isNull = /^([\w]+)\s+IS\s+(NOT\s+)?NULL$/i.exec(expr);
  if (isNull) return { col: isNull[1], op: isNull[2] ? 'IS_NOT_NULL' : 'IS_NULL' };
  const m = /^([\w]+)\s*(>=|<=|!=|<>|=|>|<)\s*(.+)$/.exec(expr);
  if (!m) guardFail('sql_parse_error', '无法解析条件: ' + expr, '演示引擎支持 =/!=/>/>=/</<=/LIKE/IN/IS NULL');
  return { col: m[1], op: m[2] === '<>' ? '!=' : m[2], value: parseValue(m[3].trim()) };
}

function parseValue(token) {
  if (/^'.*'$/.test(token) || /^".*"$/.test(token)) return token.slice(1, -1);
  if (/^-?\d+(\.\d+)?([eE][+-]?\d+)?$/.test(token)) return Number(token);
  guardFail('sql_parse_error', '无法解析字面量: ' + token, '字符串请用单引号包裹');
}

function testCompare(row, cond, colIdx, columns) {
  const raw = row[colIdx.get(cond.col)];
  const op = cond.op;
  const v = cond.value;
  switch (op) {
    case 'IS_NULL': return raw === null || raw === undefined;
    case 'IS_NOT_NULL': return !(raw === null || raw === undefined);
    case 'LIKE': return likeMatch(raw, v, false);
    case 'NOT_LIKE': return !likeMatch(raw, v, false);
    case 'IN': return v.some(x => compareEq(raw, x));
    case 'NOT_IN': return !v.some(x => compareEq(raw, x));
    case '=': return compareEq(raw, v);
    case '!=': return !compareEq(raw, v);
    case '>': return numCmp(raw, v) > 0;
    case '>=': return numCmp(raw, v) >= 0;
    case '<': return numCmp(raw, v) < 0;
    case '<=': return numCmp(raw, v) <= 0;
    default: return false;
  }
}

function likeMatch(raw, pattern) {
  const re = new RegExp('^' + pattern.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    .replace(/%/g, '.*').replace(/_/g, '.') + '$', 'i');
  return re.test(String(raw ?? ''));
}

function compareEq(raw, v) {
  if (raw === null || raw === undefined) return v === null;
  if (typeof raw === 'number') return Number(v) === raw;
  return String(raw) === String(v);
}

function numCmp(raw, v) {
  const a = typeof raw === 'number' ? raw : Number(raw);
  const b = typeof v === 'number' ? v : Number(v);
  if (!Number.isFinite(a) || !Number.isFinite(b)) {
    return String(raw ?? '').localeCompare(String(v ?? ''));
  }
  return a - b;
}

function parseSelect(sql) {
  const text = sql.trim().replace(/;+\s*$/, '');
  if (!/^select\b/i.test(text)) {
    guardFail('sql_guard_rejected', '仅允许 SELECT / WITH 查询语句', '生产引擎同样拒绝 DML/DDL');
  }
  if (text.includes(';')) guardFail('sql_guard_rejected', '不允许多条语句', '一次只执行一条 SELECT');
  if (/--|\/\*/.test(text)) guardFail('sql_guard_rejected', '不允许注释', '移除 -- 或 /* */ 后重试');
  if (FORBIDDEN.test(text)) {
    guardFail('sql_guard_rejected', '语句包含被拒绝的关键字', '只读引擎仅支持 SELECT');
  }
  // WITH 支持一层简单 CTE
  let body = text;
  const ctes = {};
  const withM = /^with\s+([\w]+)\s+as\s*\((.*)\)\s*(select[\s\S]*)$/i.exec(text);
  if (withM) {
    const name = withM[1].toLowerCase();
    ctes[name] = parseSelect(withM[2]).rows; // 递归执行 CTE
    body = withM[3];
  }

  const selectM = /^select\s+(distinct\s+)?([\s\S]+?)\s+from\s+([\w]+)([\s\S]*)$/i.exec(body);
  if (!selectM) guardFail('sql_parse_error', '无法解析 SELECT 语句', '参考: SELECT * FROM 表 LIMIT 10');
  const distinct = Boolean(selectM[1]);
  const selectPart = selectM[2].trim();
  const table = selectM[3];
  let tail = selectM[4] || '';

  // WHERE
  let whereConds = [];
  const whereM = /\s+where\s+([\s\S]+?)(?=\s+group\s+by\s+|\s+order\s+by\s+|\s+limit\s+|$)/i.exec(tail);
  if (whereM) {
    whereConds = tokenizeWhere(whereM[1]);
    tail = tail.slice(0, whereM.index) + tail.slice(whereM.index + whereM[0].length);
  }
  // GROUP BY
  let groupBy = [];
  const groupM = /\s+group\s+by\s+([\s\S]+?)(?=\s+order\s+by\s+|\s+limit\s+|$)/i.exec(tail);
  if (groupM) {
    groupBy = groupM[1].split(',').map(s => s.trim());
    tail = tail.slice(0, groupM.index) + tail.slice(groupM.index + groupM[0].length);
  }
  // ORDER BY
  let orderBy = [];
  const orderM = /\s+order\s+by\s+([\s\S]+?)(?=\s+limit\s+|$)/i.exec(tail);
  if (orderM) {
    orderBy = orderM[1].split(',').map(s => {
      const p = /^([\w]+)(\s+(asc|desc))?$/i.exec(s.trim());
      if (!p) guardFail('sql_parse_error', '无法解析 ORDER BY: ' + s, '支持 列 [ASC|DESC]');
      return { col: p[1], desc: (p[3] || 'asc').toLowerCase() === 'desc' };
    });
    tail = tail.slice(0, orderM.index) + tail.slice(orderM.index + orderM[0].length);
  }
  // LIMIT
  let limit = null;
  const limitM = /\blimit\s+(\d+)\s*$/i.exec(tail.trim());
  if (limitM) limit = Number(limitM[1]);

  return { distinct, selectPart, table, whereConds, groupBy, orderBy, limit, ctes };
}

function aggregate(fn, values) {
  const nums = values.filter(v => typeof v === 'number' && Number.isFinite(v));
  switch (fn.toUpperCase()) {
    case 'COUNT': return values.filter(v => v !== null && v !== undefined).length;
    case 'SUM': return nums.reduce((a, b) => a + b, 0);
    case 'AVG': return nums.length ? nums.reduce((a, b) => a + b, 0) / nums.length : null;
    case 'MIN': return nums.length ? Math.min(...nums) : null;
    case 'MAX': return nums.length ? Math.max(...nums) : null;
    case 'MEDIAN': {
      if (!nums.length) return null;
      const s = nums.sort((a, b) => a - b);
      return s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
    }
    default: return null;
  }
}

function execute(sql, tables, maxRows) {
  const started = Date.now();
  const q = parseSelect(sql);
  let table = q.table.toLowerCase();
  let data = q.ctes[table] || tables[table] || null;
  if (!data) {
    guardFail('table_not_found', '表不存在: ' + q.table,
      '可用表: ' + Object.keys(tables).join(', '));
  }
  const columns = data.columns;
  const colIdx = new Map(columns.map((c, i) => [c.toLowerCase(), i]));
  for (const cond of q.whereConds.flat()) {
    if (!colIdx.has(cond.col.toLowerCase())) {
      guardFail('column_not_found', '列不存在: ' + cond.col,
        '可用列: ' + columns.join(', '));
    }
  }
  let rows = data.rows.filter(row =>
    q.whereConds.every(andGroup => andGroup.every(c => testCompare(row, c, colIdx, columns))));

  // 输出列（支持 AS 别名）
  const outCols = [];
  for (const partRaw of q.selectPart.split(',').map(s => s.trim())) {
    const aliasM = /^(.*?)\s+AS\s+(\w+)$/i.exec(partRaw);
    const part = aliasM ? aliasM[1].trim() : partRaw;
    const outName = aliasM ? aliasM[2] : partRaw;
    if (part === '*') { columns.forEach(c => outCols.push({ name: c, raw: true })); continue; }
    const agg = AGG_RE.exec(part);
    if (agg) {
      outCols.push({ name: outName, agg: agg[1], arg: agg[2], raw: false });
    } else if (colIdx.has(part.toLowerCase())) {
      outCols.push({ name: outName, col: part, raw: true });
    } else {
      guardFail('column_not_found', '列不存在: ' + part, '可用列: ' + columns.join(', '));
    }
  }

  let resultRows;
  if (q.groupBy.length) {
    for (const g of q.groupBy) {
      if (!colIdx.has(g.toLowerCase())) {
        guardFail('column_not_found', '分组列不存在: ' + g, '可用列: ' + columns.join(', '));
      }
    }
    const groups = new Map();
    for (const row of rows) {
      const key = JSON.stringify(q.groupBy.map(g => row[colIdx.get(g.toLowerCase())]));
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(row);
    }
    resultRows = [...groups.values()].map(gRows => {
      const first = gRows[0];
      return outCols.map(c => {
        if (c.raw && c.col) return first[colIdx.get(c.col.toLowerCase())];
        if (c.agg) {
          if (c.agg.toUpperCase() === 'COUNT' && c.arg === '*') return gRows.length;
          const argIdx = colIdx.get(String(c.arg).toLowerCase());
          const vals = argIdx === undefined ? [] : gRows.map(r => r[argIdx]);
          return roundNum(aggregate(c.agg, vals));
        }
        return null;
      });
    });
  } else if (outCols.some(c => c.agg)) {
    // 无 GROUP BY 的全表聚合
    resultRows = [outCols.map(c => {
      if (c.raw && c.col) return rows.length ? rows[0][colIdx.get(c.col.toLowerCase())] : null;
      if (c.agg) {
        if (c.agg.toUpperCase() === 'COUNT' && c.arg === '*') return rows.length;
        const argIdx = colIdx.get(String(c.arg).toLowerCase());
        const vals = argIdx === undefined ? [] : rows.map(r => r[argIdx]);
        return roundNum(aggregate(c.agg, vals));
      }
      return null;
    })];
  } else {
    resultRows = rows.map(row => outCols.map(c =>
      c.col ? row[colIdx.get(c.col.toLowerCase())] : null));
  }

  if (q.distinct) {
    const seen = new Set();
    resultRows = resultRows.filter(r => {
      const k = JSON.stringify(r);
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    });
  }

  const outNames = outCols.map(c => c.name);
  if (q.orderBy.length) {
    for (const o of q.orderBy) {
      const idx = outNames.findIndex(n => n.toLowerCase() === o.col.toLowerCase());
      if (idx === -1) {
        guardFail('column_not_found', '排序列不存在: ' + o.col, '可用列: ' + outNames.join(', '));
      }
      resultRows.sort((a, b) => {
        const av = a[idx], bv = b[idx];
        let c;
        if (typeof av === 'number' && typeof bv === 'number') c = av - bv;
        else c = String(av ?? '').localeCompare(String(bv ?? ''));
        return o.desc ? -c : c;
      });
    }
  }

  const totalRows = resultRows.length;
  const limit = q.limit !== null ? q.limit : (maxRows || 200);
  const truncated = resultRows.length > limit;
  resultRows = resultRows.slice(0, limit);

  const elapsed = Date.now() - started;
  const sqlHash = 'sha256:' + sha256Text(sql);
  const resultHash = payloadHash({ columns: outNames, rows: resultRows });
  return {
    ok: true,
    columns: outNames,
    rows: resultRows,
    row_count: resultRows.length,
    total_rows: totalRows,
    truncated,
    max_rows: limit,
    elapsed_ms: elapsed,
    sql_hash: sqlHash,
    result_hash: resultHash,
    tables: Object.keys(tables),
  };
}

function roundNum(v) {
  return typeof v === 'number' && Number.isFinite(v)
    ? Math.round(v * 1e6) / 1e6 : v;
}

module.exports = { execute };
