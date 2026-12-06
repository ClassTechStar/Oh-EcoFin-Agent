'use strict';
/* API 密钥存储：AES-256-GCM 加密落盘（TMPDIR），绝不回传明文。 */
const crypto = require('node:crypto');
const { DISCLAIMER, nowCST, HttpError } = require('./util');

const UI_SECRET_KEYS = ['glm_key', 'deepseek_key', 'bocha_key', 'zhipu_search_key'];
// 可选数据源密钥（Tushare / 同花顺）：不阻塞启动，设置页单独展示
const OPTIONAL_SECRET_KEYS = ['tushare_token', 'hithink_finance_api_key'];
const MANAGED_SECRET_KEYS = [...UI_SECRET_KEYS, ...OPTIONAL_SECRET_KEYS];
const KEY_ENV_MAP = {
  glm_key: 'FINAGENT_GLM_KEY',
  deepseek_key: 'FINAGENT_DEEPSEEK_KEY',
  bocha_key: 'FINAGENT_BOCHA_KEY',
  zhipu_search_key: 'FINAGENT_ZHIPU_SEARCH_KEY',
  tushare_token: 'FINAGENT_TUSHARE_TOKEN',
  hithink_finance_api_key: 'HITHINK_FINANCE_API_KEY',
};
const REQUIRED_KEYS = ['glm_key', 'deepseek_key'];

class SecretStore {
  constructor(store) {
    this.store = store;
    this._key = null;
  }

  _masterKey() {
    if (this._key) return this._key;
    // 主密钥 = master_salt 的 HKDF 派生（演示环境：随状态文件存续）
    this._key = Buffer.from(crypto.hkdfSync(
      'sha256', Buffer.from(this.store.state.master_salt, 'hex'),
      Buffer.alloc(0), Buffer.from('oh-ecofin-node-secrets'), 32));
    return this._key;
  }

  setSecret(name, value) {
    const iv = crypto.randomBytes(12);
    const cipher = crypto.createCipheriv('aes-256-gcm', this._masterKey(), iv);
    const enc = Buffer.concat([cipher.update(String(value), 'utf8'), cipher.final()]);
    const tag = cipher.getAuthTag();
    this.store.state.secrets[name] = {
      value_enc: 'v1:' + iv.toString('base64') + ':' + tag.toString('base64') + ':' + enc.toString('base64'),
      updated_at: nowCST(),
    };
    this.store.save();
  }

  getSecret(name) {
    const rec = this.store.state.secrets[name];
    if (!rec) return '';
    try {
      const parts = rec.value_enc.split(':');
      const iv = Buffer.from(parts[1], 'base64');
      const tag = Buffer.from(parts[2], 'base64');
      const data = Buffer.from(parts[3], 'base64');
      const decipher = crypto.createDecipheriv('aes-256-gcm', this._masterKey(), iv);
      decipher.setAuthTag(tag);
      return Buffer.concat([decipher.update(data), decipher.final()]).toString('utf8');
    } catch (e) {
      return '';
    }
  }

  deleteSecret(name) {
    if (this.store.state.secrets[name]) {
      delete this.store.state.secrets[name];
      this.store.save();
      return true;
    }
    return false;
  }

  configured(names) {
    const out = {};
    for (const name of names) {
      out[name] = Boolean((this.store.state.secrets[name] &&
        this.getSecret(name)) || String(process.env[KEY_ENV_MAP[name] || ''] || '').trim());
    }
    return out;
  }

  missingRequired() {
    const stored = this.configured(REQUIRED_KEYS);
    return REQUIRED_KEYS.filter(k => !stored[k]);
  }
}

function api(ctx) {
  const secretStore = ctx.secrets;
  const statuses = (names = MANAGED_SECRET_KEYS) => names.map(name => {
    const envName = KEY_ENV_MAP[name] || ('FINAGENT_' + name.toUpperCase());
    const overridden = Boolean(String(process.env[envName] || '').trim());
    const stored = Boolean(ctx.store.state.secrets[name] && secretStore.getSecret(name));
    return {
      name,
      env_var: envName,
      required: REQUIRED_KEYS.includes(name),
      encrypted_stored: stored,
      env_overridden: overridden,
      source: overridden ? 'environment' : (stored ? 'encrypted_store' : 'missing'),
    };
  });
  return {
    status() {
      // keys = 主密钥（含可选数据源，与桌面端一致）；optional_keys 供前端单独分组
      return {
        keys: statuses(),
        optional_keys: statuses(OPTIONAL_SECRET_KEYS),
        disclaimer: DISCLAIMER,
      };
    },
    save(req) {
      const saved = [];
      const removed = [];
      for (const name of MANAGED_SECRET_KEYS) {
        const value = String(req[name] || '').trim();
        if (value) {
          try {
            secretStore.setSecret(name, value);
            saved.push(name);
          } catch (e) {
            throw new HttpError(400, '密钥保存失败: ' + name);
          }
        }
      }
      for (const name of req.remove || []) {
        if (MANAGED_SECRET_KEYS.includes(name) && secretStore.deleteSecret(name)) removed.push(name);
      }
      return {
        saved, removed, keys: statuses(),
        optional_keys: statuses(OPTIONAL_SECRET_KEYS),
        hint: '密钥已 AES-256-GCM 加密存储于服务端临时目录；重启后需重新录入。',
        disclaimer: DISCLAIMER,
      };
    },
  };
}

module.exports = {
  SecretStore, api, UI_SECRET_KEYS, OPTIONAL_SECRET_KEYS, KEY_ENV_MAP,
};
