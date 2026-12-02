'use strict';
/* 通用工具：哈希 / 时间 / 常量 / SSE 帧 / 稳定 JSON。 */
const crypto = require('node:crypto');

const DISCLAIMER =
  '本报告由教学演示智能体生成，仅供课程学习使用，不构成任何投资建议；' +
  '数据可能存在延迟或误差，请以交易所官方信息为准。';

const VERSION = '1.1.2-node';

function nowCST() {
  // 东八区时间字符串（与 Python 后端口径一致）
  const d = new Date(Date.now() + 8 * 3600 * 1000);
  return d.toISOString().replace('T', ' ').slice(0, 19);
}

function todayCST() {
  return nowCST().slice(0, 10);
}

function sha256Text(text) {
  return crypto.createHash('sha256').update(text, 'utf8').digest('hex');
}

function sha256Buf(buf) {
  return crypto.createHash('sha256').update(buf).digest('hex');
}

function randomHex(n) {
  return crypto.randomBytes(n).toString('hex');
}

// 稳定序列化（键排序）用于哈希
function stableStringify(value) {
  if (value === null || typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(stableStringify).join(',') + ']';
  const keys = Object.keys(value).sort();
  return '{' + keys.map(k => JSON.stringify(k) + ':' + stableStringify(value[k])).join(',') + '}';
}

function payloadHash(obj) {
  return 'sha256:' + sha256Text(stableStringify(obj));
}

function round(v, digits = 4) {
  if (!Number.isFinite(v)) return null;
  const p = Math.pow(10, digits);
  return Math.round(v * p) / p;
}

// SSE 帧：id: N / event: NAME / data: JSON（与 Python SSEEvent.sse_format 一致）
function sseFrame(id, event, payload) {
  return 'id: ' + id + '\nevent: ' + event + '\ndata: ' +
    JSON.stringify(payload ?? {}) + '\n\n';
}

// 确定性伪随机（mulberry32）
function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function hashCode(str) {
  let h = 0;
  for (let i = 0; i < str.length; i++) { h = (h * 31 + str.charCodeAt(i)) | 0; }
  return Math.abs(h);
}

// 正态分布 CDF（AB 检验 p 值近似用）
function normalCdf(x) {
  const t = 1 / (1 + 0.2316419 * Math.abs(x));
  const d = 0.3989422804014327 * Math.exp(-x * x / 2);
  let p = d * t * (0.319381530 + t * (-0.356563782 + t * (1.781477937 +
    t * (-1.821255978 + t * 1.330274429))));
  return x >= 0 ? 1 - p : p;
}

function normSf(x) { return 1 - normalCdf(x); }

class HttpError extends Error {
  constructor(status, detail) {
    super(typeof detail === 'string' ? detail : (detail && detail.message) || 'error');
    this.status = status;
    this.detail = detail;
  }
}

function ok400(code, message, hint) {
  return new HttpError(400, { code, message, hint: hint || '' });
}

module.exports = {
  DISCLAIMER, VERSION, nowCST, todayCST, sha256Text, sha256Buf, randomHex,
  stableStringify, payloadHash, round, sseFrame, mulberry32, hashCode,
  normalCdf, normSf, HttpError, ok400,
};
