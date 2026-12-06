'use strict';
/* 应用内更新（演示版）：GitHub Release 检查 + 源码/容器形态的诚实降级。
 * 口径对齐 backend/ops/updater.py：runtime=source 时只检查不安装；
 * 安装仅桌面打包版可用（本演示部署永不声称可一键安装）。 */
const { VERSION } = require('./util');

const REPO = process.env.FINAGENT_UPDATE_REPO || 'ClassTechStar/Oh-EcoFin-Agent';
const API_BASE = 'https://api.github.com';
const TIMEOUT_MS = 6000;
const TTL_MS = 60 * 60 * 1000;

const CURRENT_VERSION = String(VERSION).replace(/-node$/, '');
const SOURCE = 'github:' + REPO;

const WINDOWS_RE = /(setup.*\.exe|\.exe)$/i;
const ANDROID_RE = /\.apk$/i;

// 允许用系统浏览器打开发布的域名白名单（GitHub 域 + 资产 CDN）
const ALLOWED_HOSTS = [
  'github.com', 'api.github.com', 'objects.githubusercontent.com',
  'githubusercontent.com', 'release-assets.githubusercontent.com',
];

let cache = { result: null, at: 0 };

function nowIso() {
  return new Date().toISOString();
}

function baseResult() {
  return {
    supported: true,
    mode: 'installer',
    enabled: true,
    current_version: CURRENT_VERSION,
    runtime: 'source',
    has_update: false,
    latest: null,
    can_apply: false,
    apply_reason: '',
    source: SOURCE,
    checked_at: nowIso(),
    error: '',
    warning: '',
  };
}

function parseVersion(text) {
  const m = /(\d+)\.(\d+)\.(\d+)/.exec(String(text || ''));
  return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null;
}

function isNewer(a, b) {
  const va = parseVersion(a), vb = parseVersion(b);
  if (!va || !vb) return false;
  for (let i = 0; i < 3; i++) {
    if (va[i] > vb[i]) return true;
    if (va[i] < vb[i]) return false;
  }
  return false;
}

function pickAsset(assets, re, version) {
  if (!Array.isArray(assets)) return null;
  const found = [];
  for (const raw of assets) {
    if (!raw || typeof raw !== 'object') continue;
    const name = String(raw.name || '');
    if (!re.test(name)) continue;
    const url = String(raw.browser_download_url || raw.url || '');
    if (!url) continue;
    let sha = String(raw.digest || raw.sha256 || '').trim().toLowerCase();
    if (sha.startsWith('sha256:')) sha = sha.slice(7);
    if (!/^[0-9a-f]{64}$/.test(sha)) sha = '';
    found.push({ name, url, size: Number(raw.size || 0), sha256: sha || null });
  }
  if (!found.length) return null;
  const preferred = found.filter(a => version && a.name.includes(version));
  return (preferred.length ? preferred : found)[0];
}

function parseRelease(data) {
  if (!data || typeof data !== 'object') throw new Error('更新源返回格式异常');
  const tag = String(data.tag_name || data.tag || '');
  const version = (parseVersion(tag) ? tag.replace(/^[vV]/, '') : '') ||
    String(data.version || '').replace(/^[vV]/, '');
  if (!parseVersion(version)) throw new Error('更新源未提供可识别的版本号');
  return {
    version,
    title: String(data.name || tag || version),
    notes: String(data.body || data.notes || '').slice(0, 8000),
    html_url: String(data.html_url || ''),
    published_at: String(data.published_at || ''),
    tag,
    windows: pickAsset(data.assets, WINDOWS_RE, version),
    android: pickAsset(data.assets, ANDROID_RE, version),
  };
}

async function fetchLatest() {
  const url = API_BASE + '/repos/' + REPO + '/releases/latest';
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const resp = await fetch(url, {
      headers: {
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'oh-ecofin-agent-demo/' + CURRENT_VERSION,
      },
      signal: controller.signal,
    });
    if (!resp.ok) throw new Error('GitHub HTTP ' + resp.status);
    return await resp.json();
  } finally {
    clearTimeout(timer);
  }
}

async function performCheck() {
  const result = baseResult();
  const release = parseRelease(await fetchLatest());
  result.latest = release;
  if (!isNewer(release.version, CURRENT_VERSION)) return result;
  result.has_update = true;
  // 容器/源码运行形态：只能提示手动下载，绝不允许一键安装
  result.apply_reason = '当前为容器/源码运行形态，请手动下载安装包';
  result.can_apply = false;
  return result;
}

async function check(force) {
  const fresh = cache.result && Date.now() - cache.at < TTL_MS;
  if (fresh && !force) return { ...cache.result };
  let result;
  try {
    result = await performCheck();
  } catch (e) {
    result = baseResult();
    result.error = e && e.name === 'AbortError'
      ? '检查更新超时：当前部署无法访问 GitHub（演示环境可能限制外网）'
      : '检查更新失败：' + (e && e.message ? e.message : String(e));
  }
  cache = { result, at: Date.now() };
  return { ...result };
}

function status() {
  return {
    state: 'idle', stage: 'idle',
    received: 0, total: 0,
    error: '', message: '',
    current_version: CURRENT_VERSION,
    runtime: 'source',
  };
}

function apply() {
  const e = new Error('当前运行形态不支持应用内安装，请手动下载安装包');
  e.isUpdateError = true;
  throw e;
}

function openLink(rawUrl) {
  let parsed;
  try { parsed = new URL(String(rawUrl || '')); } catch (e) { parsed = null; }
  if (!parsed || parsed.protocol !== 'https:') {
    const e = new Error('更新地址必须是 https 链接'); e.isUpdateError = true; throw e;
  }
  const host = parsed.hostname.toLowerCase();
  const allowed = ALLOWED_HOSTS.some(a => host === a || host.endsWith('.' + a));
  if (!allowed) {
    const e = new Error('更新地址不在白名单内'); e.isUpdateError = true; throw e;
  }
  // 服务端容器无系统浏览器；前端仅在桌面打包态调用本接口
  return { ok: true, opened: false, url: parsed.toString() };
}

module.exports = {
  check, status, apply, openLink,
  CURRENT_VERSION, REPO, ALLOWED_HOSTS,
};
