'use strict';
/* 运行时状态：JSON 文件持久化（TMPDIR，演示环境可容忍重启丢失）。
 * 平台契约：写文件只允许 ${TMPDIR:-/tmp}；启动时目录为空也能正常工作。 */
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');

function defaultState() {
  return {
    sessions: {},        // sid -> {id,title,created_at,status}
    messages: {},        // sid -> [{id,role,content,tool_call_id,created_at}]
    events: {},          // sid -> [{id,event,payload}]（重放用，环形裁剪）
    event_seqs: {},      // sid -> nextId
    feedback: [],        // {id,session_id,run_id,rating,comment,prompt_version,created_at}
    llm_calls: [],       // {model,tier,role,tokens_in,tokens_out,cost_cents,created_at}
    orders: [],          // 模拟盘订单
    risk_events: [],     // 风控事件
    broker: null,        // 模拟盘账户状态
    decisions: [],       // 决策记录
    attributions: [],    // T+N 归因记录
    debate_runs: [],     // 辩论运行与指标
    signals: [],         // 信号历史
    reports: {},         // rid -> spec（含 files 元信息）
    evidence: [],        // 证据账本
    claims: [],          // 数字断言
    audit_events: [],
    runs: [],            // agent 运行记录
    query_audit: [],
    secrets: {},         // name -> {value_enc, updated_at}
    master_salt: null,   // 密钥加密主密钥材料（首次启动生成）
    datasets: [],        // {dataset_id,name,table_name,versions:[{version,sha256,rows,columns,created_at}],data}
  };
}

class Store {
  constructor(dir) {
    this.dir = dir;
    this.file = path.join(dir, 'state.json');
    this.state = defaultState();
    this._dirty = false;
    this._timer = null;
  }

  load() {
    fs.mkdirSync(this.dir, { recursive: true });
    try {
      if (fs.existsSync(this.file)) {
        const raw = JSON.parse(fs.readFileSync(this.file, 'utf8'));
        this.state = Object.assign(defaultState(), raw);
      }
    } catch (e) {
      // 状态损坏时按空库启动（演示可容忍）
      this.state = defaultState();
    }
    if (!this.state.master_salt) {
      this.state.master_salt = require('./util').randomHex(32);
      this.save();
    }
  }

  save() {
    try {
      const tmp = this.file + '.tmp';
      fs.writeFileSync(tmp, JSON.stringify(this.state), 'utf8');
      fs.renameSync(tmp, this.file);
      this._dirty = false;
    } catch (e) { /* 演示环境尽力而为 */ }
  }

  saveSoon() {
    this._dirty = true;
    if (this._timer) return;
    this._timer = setTimeout(() => {
      this._timer = null;
      if (this._dirty) this.save();
    }, 800);
    this._timer.unref();
  }

  // ---------- 会话 ----------
  createSession(title = '') {
    const sid = require('./util').randomHex(8);
    const s = { id: sid, title: title || '新会话', created_at: require('./util').nowCST(), status: 'active' };
    this.state.sessions[sid] = s;
    this.state.messages[sid] = [];
    this.state.events[sid] = [];
    this.state.event_seqs[sid] = 1;
    this.saveSoon();
    return s;
  }

  getSession(sid) { return this.state.sessions[sid] || null; }

  renameSession(sid, title) {
    const s = this.state.sessions[sid];
    if (s) { s.title = (title || '').slice(0, 24) || s.title; this.saveSoon(); }
  }

  listSessions() {
    return Object.values(this.state.sessions)
      .sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''));
  }

  insertMessage(sid, role, content) {
    if (!this.state.messages[sid]) this.state.messages[sid] = [];
    const list = this.state.messages[sid];
    list.push({
      id: list.length + 1, role, content: String(content).slice(0, 8000),
      created_at: require('./util').nowCST(),
    });
    if (list.length > 200) list.splice(0, list.length - 200);
    this.saveSoon();
  }

  nextEventId(sid) {
    if (!this.state.event_seqs[sid]) this.state.event_seqs[sid] = 1;
    return this.state.event_seqs[sid]++;
  }

  appendEvent(sid, id, event, payload) {
    if (!this.state.events[sid]) this.state.events[sid] = [];
    const arr = this.state.events[sid];
    arr.push({ id, event, payload });
    while (arr.length > 300) arr.shift();
    this.saveSoon();
  }

  loadEventsAfter(sid, lastId) {
    return (this.state.events[sid] || []).filter(e => e.id > lastId);
  }
}

module.exports = { Store, defaultState };
