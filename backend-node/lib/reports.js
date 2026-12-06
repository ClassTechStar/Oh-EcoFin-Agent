'use strict';
/* M5/M7 报告与可信审计：块重执行 → 证据账本 → 数字审计 → G1-G5 闸门
 * → HTML 导出（内嵌 ECharts 资产）。Word/Excel 在演示版中降级为 HTML。 */
const fs = require('node:fs');
const path = require('node:path');
const { DISCLAIMER, nowCST, sha256Text, payloadHash, randomHex,
  HttpError, ok400 } = require('./util');

// 数字抽取（与 Python number_audit 同口径的教学子集）
function extractNumbers(text) {
  const out = [];
  if (!text) return out;
  const t = String(text);
  const dateRe = /\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{2}:\d{2}(:\d{2})?/g;
  const cleaned = t.replace(dateRe, ' ');
  const re = /(\d{1,3}(,\d{3})+(\.\d+)?)(\s*万|\s*亿)?%?|(\d+(\.\d+)?)\s*(%|％|万|亿)|(?<![\d.,])(\d+(?:\.\d+)?)(?![\d.%])/g;
  let m;
  while ((m = re.exec(cleaned)) !== null) {
    const raw = (m[1] || m[5] || m[8] || '').replace(/,/g, '');
    const unit = (m[4] || m[7] || '').trim();
    let num = Number(raw);
    if (!Number.isFinite(num)) continue;
    if (unit === '万') num *= 1e4;
    if (unit === '亿') num *= 1e8;
    // 屏蔽股票代码/年份/序号；无单位纯数字需 ≥4 位或含小数（避免误伤"5 个"类序数）
    const before = cleaned.slice(Math.max(0, m.index - 2), m.index);
    if (/^\d{6}$/.test(raw)) continue;
    if (!unit && !raw.includes('.') && raw.length < 4) continue;
    if (unit === '' && /^(19|20)\d{2}$/.test(raw) && !before.includes('%')) continue;
    out.push({ value: num, text: m[0], unit });
  }
  return out;
}

class ReportService {
  constructor(ctx) {
    this.ctx = ctx;
    this.analysis = ctx.analysisApi;
    this.maxTableRows = 100;
    this.maxBlocks = 12;
    this.reportDir = path.join(ctx.runtimeDir, 'reports');
    this._echarts = null;
  }

  _echartsAsset() {
    if (this._echarts !== null) return this._echarts;
    try {
      this._echarts = fs.readFileSync(
        path.join(__dirname, '..', 'assets', 'echarts.min.js'), 'utf8');
    } catch (e) {
      this._echarts = '';
    }
    return this._echarts;
  }

  compose(request) {
    const blocksReq = Array.isArray(request.blocks) ? request.blocks : [];
    if (blocksReq.length > this.maxBlocks) {
      throw ok400('too_many_blocks', '报告块数超过上限: ' + blocksReq.length + ' > ' + this.maxBlocks, '');
    }
    const reportId = 'rpt_' + randomHex(6);
    const createdAt = nowCST();
    const blocks = [];
    const sources = [];
    const datasetsMap = {};
    const evidenceRows = [];
    const claimRows = [];
    let blockIdx = 0;

    for (const blockReq of blocksReq) {
      blockIdx++;
      const blockId = 'b' + blockIdx;
      const type = String(blockReq.type || 'text');
      if (type === 'analysis') {
        const result = this.analysis.runModule(this.ctx, blockReq.module,
          blockReq.dataset_id, blockReq.params, blockReq.version);
        const table = (result.data && result.data.table) || null;
        const dataset = result.dataset;
        datasetsMap[dataset.dataset_id] = {
          dataset_id: dataset.dataset_id, name: dataset.name,
          version: dataset.version, sha256: dataset.sha256,
        };
        if (table) this._tableEvidence(evidenceRows, reportId, blockId, 'analysis', table);
        blocks.push({
          id: blockId, type: 'analysis',
          title: blockReq.title || (result.label + '（' + dataset.name + ' v' + dataset.version + '）'),
          module: blockReq.module, dataset_id: blockReq.dataset_id,
          params: result.params,
          table, data: result.data,
          warnings: result.warnings || [],
          chart: result.chart,
          chart_image: '',
          source: {
            type: 'analysis', block_id: blockId,
            block_title: blockReq.title || result.label,
            result_hash: result.result_hash,
            chart_spec_hash: result.chart ? result.chart.spec_hash : '',
            sql_hash: '', dataset_id: dataset.dataset_id,
            dataset_name: dataset.name, dataset_version: dataset.version,
            dataset_sha256: dataset.sha256,
          },
        });
        sources.push(blocks[blocks.length - 1].source);
      } else if (type === 'sql') {
        const sql = String(blockReq.sql || '').trim();
        if (!sql) throw ok400('empty_block', 'SQL 块内容为空: ' + blockId, '');
        const result = this.ctx.sqlExecute(sql, this.maxTableRows,
          blockReq.dataset_id ? [blockReq.dataset_id] : null);
        if (result.dataset_info) {
          datasetsMap[result.dataset_info.dataset_id] = result.dataset_info;
        }
        this._tableEvidence(evidenceRows, reportId, blockId, 'sql', {
          columns: result.columns, rows: result.rows,
        });
        blocks.push({
          id: blockId, type: 'sql',
          title: blockReq.title || 'SQL 查询',
          sql, table: { columns: result.columns, rows: result.rows },
          warnings: [],
          chart: null, chart_image: '',
          source: {
            type: 'sql', block_id: blockId, block_title: blockReq.title || 'SQL 查询',
            result_hash: result.result_hash, chart_spec_hash: '',
            sql_hash: result.sql_hash,
            dataset_id: blockReq.dataset_id || '',
            dataset_name: result.dataset_info ? result.dataset_info.name : '',
            dataset_version: result.dataset_info ? result.dataset_info.version : null,
            dataset_sha256: result.dataset_info ? result.dataset_info.sha256 : '',
          },
        });
        sources.push(blocks[blocks.length - 1].source);
      } else if (type === 'text') {
        const text = String(blockReq.text || '');
        const title = blockReq.title || '说明';
        const numbers = extractNumbers(text);
        const claims = numbers.map((num, i) => {
          const matchEvidence = evidenceRows.find(e =>
            e.value_num !== null && Math.abs(e.value_num - num.value) <
              Math.max(1e-9, Math.abs(num.value) * 1e-6));
          return {
            id: 'clm_' + reportId.slice(4) + '_' + blockId + '_' + i,
            report_id: reportId, block_id: blockId,
            claim: title + ' 中数字 ' + num.text,
            value: num.value, unit: num.unit,
            evidence_ids: matchEvidence ? [matchEvidence.id] : [],
            passed: Boolean(matchEvidence),
            created_at: createdAt,
          };
        });
        claimRows.push(...claims);
        blocks.push({
          id: blockId, type: 'text', title, text,
          source: {
            type: 'narrative', block_id: blockId, block_title: title,
            result_hash: '', chart_spec_hash: '', sql_hash: '',
            dataset_id: '', dataset_name: '', dataset_version: null,
            dataset_sha256: '',
          },
          warnings: [], chart: null, chart_image: '',
        });
        sources.push(blocks[blocks.length - 1].source);
      } else {
        throw ok400('invalid_block_type', '未知报告块类型: ' + type,
          '支持 analysis / sql / text');
      }
    }

    const spec = {
      report_id: reportId,
      title: String(request.title || '未命名报告'),
      subtitle: String(request.subtitle || ''),
      status: 'auditing',
      created_at: createdAt,
      request: { title: request.title, subtitle: request.subtitle, blocks: blocksReq },
      blocks,
      sources,
      datasets: Object.values(datasetsMap).sort((a, b) => String(a.name).localeCompare(String(b.name))),
      max_table_rows: this.maxTableRows,
      disclaimer: DISCLAIMER,
    };
    spec.spec_hash = payloadHash({
      title: spec.title, subtitle: spec.subtitle, blocks: spec.blocks,
      sources: spec.sources, datasets: spec.datasets,
      max_table_rows: spec.max_table_rows, disclaimer: spec.disclaimer,
    });
    spec.manifest = {
      report_id: reportId, spec_hash: spec.spec_hash,
      generated_at: createdAt, software: 'oh-ecofin-agent/1.1.6-node',
      datasets: spec.datasets.map(d => ({
        dataset_id: d.dataset_id, name: d.name, version: d.version, sha256: d.sha256,
      })),
      blocks: spec.blocks.map(b => ({
        id: b.id, type: b.type, title: b.title,
        result_hash: (b.source || {}).result_hash || '',
        chart_spec_hash: (b.source || {}).chart_spec_hash || '',
        sql_hash: (b.source || {}).sql_hash || '',
        dataset_sha256: (b.source || {}).dataset_sha256 || '',
      })),
    };

    const audit = this._audit(spec, evidenceRows, claimRows);
    spec.audit = audit;
    const status = audit.status === 'passed' ? 'ready' : 'blocked';
    spec.status = status;

    this.ctx.store.state.evidence.push(...evidenceRows);
    this.ctx.store.state.claims.push(...claimRows);
    for (const gate of audit.gates) {
      this.ctx.store.state.audit_events.push({
        report_id: reportId, level: gate.status === 'passed' ? 'info' : 'warn',
        gate: gate.gate, detail: gate.detail, created_at: nowCST(),
      });
    }

    if (status === 'blocked') {
      this.ctx.store.state.reports[reportId] = spec;
      this.ctx.store.saveSoon();
      throw Object.assign(new HttpError(400, {
        code: 'audit_blocked',
        message: '报告数字未通过证据审计：' + audit.claims_failed + ' 个数字缺证据',
        hint: '删除或修正无证据来源的数字，或加入对应分析/SQL 块',
        report_id: reportId,
        audit: {
          status: audit.status,
          gates: audit.gates,
          violations: audit.violations,
          evidence_count: audit.evidence_count,
          claims_total: audit.claims_total,
          claims_failed: audit.claims_failed,
        },
      }), { audit: audit, report_id: reportId, isAuditError: true });
    }

    const files = this._renderHtml(spec);
    spec.files = files;
    this.ctx.store.state.reports[reportId] = spec;
    this.ctx.store.saveSoon();
    return spec;
  }

  _tableEvidence(evidenceRows, reportId, blockId, sourceType, table) {
    const columns = table.columns || [];
    const rows = table.rows || [];
    const maxRows = Math.min(rows.length, 50);
    const maxCols = Math.min(columns.length, 20);
    for (let ri = 0; ri < maxRows; ri++) {
      for (let ci = 0; ci < maxCols; ci++) {
        const v = rows[ri][ci];
        if (typeof v === 'number' && Number.isFinite(v)) {
          evidenceRows.push({
            id: 'ev_' + reportId.slice(4) + '_' + blockId + '_' + ri + '_' + ci,
            report_id: reportId, run_id: '', tool_call_id: '',
            block_id: blockId,
            source: sourceType,
            locator: 'row ' + (ri + 1) + ' / 列 ' + columns[ci],
            excerpt: String(columns[ci]) + ' = ' + v,
            value_hash: 'sha256:' + sha256Text(String(v)),
            value_num: v,
            value_text: String(v),
            created_at: nowCST(),
          });
        }
      }
    }
  }

  _audit(spec, evidenceRows, claimRows) {
    const gates = [];
    const violations = [];
    // G1 来源
    const missingSource = spec.blocks.filter(b => {
      const s = b.source || {};
      return s.type !== 'narrative' && !s.result_hash && !s.sql_hash;
    });
    gates.push({
      gate: 'G1_SOURCE',
      status: missingSource.length ? 'failed' : 'passed',
      detail: missingSource.length
        ? '存在无来源块: ' + missingSource.map(b => b.id).join(', ')
        : '全部分析/SQL 块均含数据集版本与结果哈希',
    });
    if (missingSource.length) {
      violations.push({ gate: 'G1_SOURCE', detail: '块 ' + missingSource.map(b => b.id).join(', ') + ' 缺少来源哈希' });
    }
    // G2 证据
    gates.push({
      gate: 'G2_EVIDENCE',
      status: evidenceRows.length ? 'passed' : 'failed',
      detail: evidenceRows.length ? '证据账本 ' + evidenceRows.length + ' 条' : '证据账本为空',
    });
    if (!evidenceRows.length) violations.push({ gate: 'G2_EVIDENCE', detail: '无任何证据登记' });
    // G3 数字
    const claimsFailed = claimRows.filter(c => !c.passed);
    gates.push({
      gate: 'G3_NUMBERS',
      status: claimsFailed.length ? 'failed' : 'passed',
      detail: claimRows.length
        ? '数字断言 ' + claimRows.length + ' 条，未通过 ' + claimsFailed.length + ' 条'
        : '无文本数字断言',
    });
    for (const c of claimsFailed) {
      violations.push({ gate: 'G3_NUMBERS', detail: '数字 ' + c.value + '（' + c.claim + '）缺证据' });
    }
    // G4 图表
    const badCharts = spec.blocks.filter(b => b.chart && !b.chart.spec_hash);
    gates.push({
      gate: 'G4_CHART',
      status: badCharts.length ? 'failed' : 'passed',
      detail: badCharts.length ? '存在无 spec_hash 的图表' : '图表规格哈希完整',
    });
    if (badCharts.length) violations.push({ gate: 'G4_CHART', detail: '块 ' + badCharts.map(b => b.id).join(', ') + ' 图表哈希缺失' });
    // G5 manifest
    const dsOk = spec.datasets.every(d => d.sha256 && d.version);
    gates.push({
      gate: 'G5_MANIFEST',
      status: dsOk ? 'passed' : 'failed',
      detail: dsOk ? 'manifest 含全部数据集 sha256/版本' : 'manifest 数据集信息不完整',
    });
    if (!dsOk) violations.push({ gate: 'G5_MANIFEST', detail: '数据集 sha256/版本缺失' });
    return {
      status: violations.length ? 'blocked' : 'passed',
      gates,
      violations,
      evidence_count: evidenceRows.length,
      claims_total: claimRows.length,
      claims_failed: claimsFailed.length,
      claims: claimRows,
      evidence: evidenceRows,
    };
  }

  _renderHtml(spec) {
    const dir = path.join(this.reportDir, spec.report_id);
    fs.mkdirSync(dir, { recursive: true });
    const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    const chartsJs = [];
    const sections = spec.blocks.map(b => {
      let html = '<section class="block"><h2>' + esc(b.title) +
        ' <span class="tag">' + esc(b.type) + '</span></h2>';
      if (b.type === 'text') {
        html += '<p class="text">' + esc(b.text).replace(/\n/g, '<br>') + '</p>';
      }
      if (b.table) {
        const rows = b.table.rows.slice(0, spec.max_table_rows);
        html += '<table><thead><tr>' +
          b.table.columns.map(c => '<th>' + esc(c) + '</th>').join('') +
          '</tr></thead><tbody>' +
          rows.map(r => '<tr>' + r.map(v => '<td>' + esc(v) + '</td>').join('') + '</tr>').join('') +
          '</tbody></table>';
        if (b.table.rows.length > spec.max_table_rows) {
          html += '<p class="note">表格已截断（' + spec.max_table_rows + '/' + b.table.rows.length + ' 行）</p>';
        }
      }
      if (b.chart && b.chart.option) {
        const cid = 'chart_' + b.id;
        html += '<div id="' + cid + '" class="chart"></div>';
        chartsJs.push('echarts.init(document.getElementById("' + cid +
          '")).setOption(' + JSON.stringify(b.chart.option) + ');');
      }
      if (b.warnings && b.warnings.length) {
        html += '<p class="warn">⚠ ' + b.warnings.map(esc).join('；') + '</p>';
      }
      const s = b.source || {};
      html += '<p class="meta">来源: ' + esc(s.type) +
        (s.dataset_name ? ' · 数据集 ' + esc(s.dataset_name) + ' v' + esc(s.dataset_version) : '') +
        (s.result_hash ? ' · result_hash ' + esc(String(s.result_hash).slice(0, 18)) + '…' : '') +
        (s.sql_hash ? ' · sql_hash ' + esc(String(s.sql_hash).slice(0, 18)) + '…' : '') +
        '</p></section>';
      return html;
    }).join('\n');

    const manifest = JSON.stringify(spec.manifest, null, 2);
    const html = '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">' +
      '<meta name="viewport" content="width=device-width, initial-scale=1">' +
      '<title>' + esc(spec.title) + '</title><style>' +
      'body{font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;max-width:900px;margin:0 auto;padding:32px 20px;color:#1a1f36;background:#fafbfc}' +
      'h1{font-size:24px;margin-bottom:4px}h2{font-size:17px;margin:0 0 10px}header{border-bottom:2px solid #e3e6ef;padding-bottom:12px;margin-bottom:20px}' +
      '.tag{font-size:11px;background:#e8ecf5;color:#4a5a8a;border-radius:4px;padding:2px 6px;vertical-align:middle}' +
      '.block{background:#fff;border:1px solid #e3e6ef;border-radius:10px;padding:18px;margin:16px 0}' +
      'table{border-collapse:collapse;width:100%;font-size:13px}.note{color:#8a92a8;font-size:12px}' +
      'th{background:#f2f4fa;text-align:left;padding:6px 10px;border:1px solid #e3e6ef}' +
      'td{padding:6px 10px;border:1px solid #eef0f6}' +
      '.text{line-height:1.8;white-space:normal}.meta{color:#8a92a8;font-size:12px;margin:10px 0 0}.warn{color:#b45309;font-size:13px}' +
      '.chart{width:100%;height:380px}.manifest{background:#fff;border:1px solid #e3e6ef;border-radius:10px;padding:16px;font-size:12px;white-space:pre-wrap;color:#4a5568}' +
      '.disclaimer{color:#8a92a8;font-size:12px;margin-top:24px;text-align:center}' +
      '</style></head><body><header><h1>' + esc(spec.title) + '</h1>' +
      (spec.subtitle ? '<p class="meta">' + esc(spec.subtitle) + '</p>' : '') +
      '<p class="meta">报告ID ' + esc(spec.report_id) + ' · 生成于 ' + esc(spec.created_at) +
      ' · spec_hash ' + esc(String(spec.spec_hash).slice(0, 24)) + '…</p></header>' +
      sections +
      '<h2 style="margin-top:28px">Run Manifest</h2><div class="manifest">' + esc(manifest) + '</div>' +
      (chartsJs.length ? '<script>' + this._echartsAsset() + '</script><script>' + chartsJs.join('\n') + '</script>' : '') +
      '<p class="disclaimer">' + esc(DISCLAIMER) + '</p></body></html>';
    const file = path.join(dir, 'report.html');
    fs.writeFileSync(file, html, 'utf8');
    const digest = sha256Text(html);
    return [{
      format: 'html', filename: 'report.html',
      sha256: 'sha256:' + digest, bytes: Buffer.byteLength(html, 'utf8'),
    }];
  }

  exportPath(reportId, fmt) {
    const spec = this.ctx.store.state.reports[reportId];
    if (!spec) throw ok400('report_not_found', '报告不存在: ' + reportId, '');
    const row = (spec.files || []).find(f => f.format === fmt);
    if (!row) {
      if (fmt === 'docx' || fmt === 'xlsx') {
        throw ok400('export_not_found',
          '演示版未生成 ' + fmt.toUpperCase() + ' 导出（Word/Excel 导出在演示部署中降级）',
          '使用 html 格式导出，图表交互完整');
      }
      throw ok400('export_not_found', '报告没有 ' + fmt + ' 导出', '');
    }
    const p = path.join(this.reportDir, reportId, row.filename);
    if (!fs.existsSync(p)) throw ok400('export_not_found', '导出文件缺失', '尝试重新生成报告');
    return { path: p, filename: row.filename, buffer: fs.readFileSync(p) };
  }

  get(reportId) {
    const spec = this.ctx.store.state.reports[reportId];
    if (!spec) throw ok400('report_not_found', '报告不存在: ' + reportId, '');
    return spec;
  }

  list(limit) {
    const rows = Object.values(this.ctx.store.state.reports)
      .sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))
      .slice(0, limit || 50)
      .map(spec => ({
        report_id: spec.report_id,
        title: spec.title,
        subtitle: spec.subtitle || '',
        status: spec.status,
        created_at: spec.created_at,
        block_count: (spec.blocks || []).length,
        dataset_count: (spec.datasets || []).length,
        spec_hash: spec.spec_hash || '',
        audit_status: (spec.audit || {}).status || '',
        evidence_count: (spec.audit || {}).evidence_count || 0,
        claims_total: (spec.audit || {}).claims_total || 0,
        claims_failed: (spec.audit || {}).claims_failed || 0,
        files: (spec.files || []).map(f => ({
          format: f.format, filename: f.filename, sha256: f.sha256, bytes: f.bytes,
        })),
      }));
    return rows;
  }

  rerun(reportId) {
    const old = this.ctx.store.state.reports[reportId];
    if (!old) throw ok400('report_not_found', '报告不存在: ' + reportId, '');
    const reqData = old.request;
    if (!reqData) throw ok400('no_request', '报告缺少原始请求，无法重跑', '');
    let newSpec;
    try {
      newSpec = this.compose(reqData);
    } catch (e) {
      if (e.isAuditError) {
        return {
          same: false, blocked: true,
          old_report_id: reportId, report_id: e.report_id || '',
          audit: e.audit,
          differences: ['重跑报告仍被审计阻断'],
        };
      }
      throw e;
    }
    const differences = [];
    if (old.spec_hash !== newSpec.spec_hash) differences.push('spec_hash 不一致');
    const oldDs = new Map((old.datasets || []).map(d => [d.dataset_id, d]));
    const newDs = new Map((newSpec.datasets || []).map(d => [d.dataset_id, d]));
    for (const id of new Set([...oldDs.keys(), ...newDs.keys()])) {
      const o = oldDs.get(id) || {}, n = newDs.get(id) || {};
      if (o.version !== n.version) differences.push('数据集 ' + id + ' 版本不一致');
      if (o.sha256 !== n.sha256) differences.push('数据集 ' + id + ' sha256 不一致');
    }
    const oldBlocks = new Map((old.blocks || []).map(b => [b.id, b]));
    const newBlocks = new Map((newSpec.blocks || []).map(b => [b.id, b]));
    for (const id of new Set([...oldBlocks.keys(), ...newBlocks.keys()])) {
      const o = (oldBlocks.get(id) || {}).source || {};
      const n = (newBlocks.get(id) || {}).source || {};
      for (const key of ['result_hash', 'chart_spec_hash', 'sql_hash']) {
        if ((o[key] || '') !== (n[key] || '')) differences.push('块 ' + id + ' ' + key + ' 不一致');
      }
    }
    return {
      same: differences.length === 0, blocked: false,
      old_report_id: reportId, report_id: newSpec.report_id,
      old_spec_hash: old.spec_hash || '', new_spec_hash: newSpec.spec_hash || '',
      differences,
    };
  }

  auditDetail(reportId) {
    const spec = this.get(reportId);
    const audit = spec.audit || {};
    const claims = this.ctx.store.state.claims.filter(c => c.report_id === reportId);
    const evidence = this.ctx.store.state.evidence.filter(e => e.report_id === reportId);
    return {
      gates: audit.gates || [],
      violations: audit.violations || [],
      claims,
      evidence,
      manifest: spec.manifest || {},
    };
  }
}

function api(ctx) {
  const service = new ReportService(ctx);
  ctx.reportService = service;
  return {
    list(limit) {
      const rows = service.list(limit);
      return { reports: rows, count: rows.length, disclaimer: DISCLAIMER };
    },
    compose(req) { return service.compose(req); },
    get(id) { return { ...service.get(id), disclaimer: DISCLAIMER }; },
    export(id, fmt) { return service.exportPath(id, fmt); },
    rerun(id) { return { ...service.rerun(id), disclaimer: DISCLAIMER }; },
    auditList(limit) {
      const rows = service.list(limit);
      return { reports: rows, count: rows.length, disclaimer: DISCLAIMER };
    },
    auditDetail(id) {
      return { ...service.auditDetail(id), disclaimer: DISCLAIMER };
    },
  };
}

module.exports = { ReportService, api, extractNumbers };
