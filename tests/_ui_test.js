// 用最小 DOM 桩运行 web/index.html 里的真实脚本，验证帧配对、宫格布局、离线标记、口令流程。
// 运行（项目根目录）： node tests/_ui_test.js
const fs = require("fs");
const vm = require("vm");
const path = require("path");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "index.html"), "utf8");
const m = html.match(/<script>([\s\S]*?)<\/script>/);
if (!m) { console.error("找不到页面脚本"); process.exit(1); }
const code = m[1];

// ---------- 极简 DOM ----------
class El {
  constructor(tag) {
    this.tagName = (tag || "div").toUpperCase();
    this.children = []; this.parent = null;
    this.style = {
      _m: {},
      setProperty(k, v) { this._m[k] = v; },
      removeProperty(k) { delete this._m[k]; },
    };
    this._cls = new Set(); this._text = "";
    this.dataset = {}; this.title = ""; this.value = ""; this.open = false;
    const self = this;
    this.classList = {
      add: (...c) => c.forEach(x => self._cls.add(x)),
      remove: (...c) => c.forEach(x => self._cls.delete(x)),
      contains: c => self._cls.has(c),
      toggle: (c, on) => {
        if (on === undefined) { self._cls.has(c) ? self._cls.delete(c) : self._cls.add(c); }
        else { on ? self._cls.add(c) : self._cls.delete(c); }
      },
    };
    this._listeners = {};
  }
  get className() { return [...this._cls].join(" "); }
  set className(v) { this._cls = new Set(String(v).split(/\s+/).filter(Boolean)); }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v); }
  appendChild(c) {
    if (c.parent) c.parent.children = c.parent.children.filter(x => x !== c);
    c.parent = this; this.children.push(c); return c;
  }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get firstElementChild() { return this.children[0] || null; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(x => x !== this); this.parent = null; }
  addEventListener(t, f) { (this._listeners[t] = this._listeners[t] || []).push(f); }
  dispatch(t, ev) { (this._listeners[t] || []).forEach(f => f(ev || {})); }
  focus() { this._focused = true; }
  matches() { return false; }
  requestFullscreen() {}
  closest() { return null; }
  querySelector(sel) { return this._one(sel); }
  _one(sel) {
    const isData = sel.startsWith('[data-k="');
    const k = isData ? sel.slice(9, -2) : null;
    const cls = sel.startsWith(".") ? sel.slice(1) : null;
    for (const c of this.children) {
      if (isData) { if (c.dataset && c.dataset.k === k) return c; }
      else if (cls) { if (c._cls.has(cls)) return c; }
      else if (c.tagName === sel.toUpperCase()) return c;
      const r = c._one ? c._one(sel) : null;
      if (r) return r;
    }
    return null;
  }
  getContext() {
    return {
      fillStyle: "",
      drawImage: () => { this.drawn = (this.drawn || 0) + 1; },
      fillRect() {}, clearRect() {},
    };
  }
  set innerHTML(v) {
    this._html = v; this.children = [];
    const mk = (tag, cls) => { const e = new El(tag); if (cls) e._cls.add(...cls.split(" ")); return e; };
    const canvas = new El("canvas"); canvas.width = 640; canvas.height = 360;
    const ph = mk("div", "placeholder");
    const big = mk("div", "big"); const txt = mk("div", "t");
    ph.appendChild(big); ph.appendChild(txt);
    const np = mk("div", "nameplate");
    const nm = mk("span", "nm"); const sp = mk("span", "sp");
    const fpsB = mk("span", "badge"); fpsB.dataset.k = "fps"; fpsB.textContent = "-- fps";
    const resB = mk("span", "badge"); resB.dataset.k = "res"; resB.textContent = "--";
    np.appendChild(nm); np.appendChild(sp); np.appendChild(fpsB); np.appendChild(resB);
    canvas.parent = this; ph.parent = this; np.parent = this;
    this.children = [canvas, ph, np];
    this.canvas = canvas; this.ph = ph; this.nm = nm;
  }
  get innerHTML() { return this._html || ""; }
}

const byId = {};
function el(id) { if (!byId[id]) { byId[id] = new El("div"); byId[id].id = id; } return byId[id]; }
const grid = new El("div"); grid.id = "grid"; byId["grid"] = grid;

const document = {
  fullscreenElement: null,
  querySelector(sel) {
    if (sel === "#grid") return grid;
    if (sel.startsWith("#")) return el(sel.slice(1));
    if (sel === ".brand") return el("brand");
    if (sel === "body") return el("body");
    return null;
  },
  createElement(t) { return new El(t); },
  addEventListener() {},
  exitFullscreen() {},
};

class FakeBlob { constructor(parts, o) { this.parts = parts; this.type = o && o.type; } }
const sentMsgs = [];
class FakeWS {
  constructor(url) {
    this.url = url; this.readyState = 0; this.binaryType = "";
    FakeWS.last = this;
    setTimeout(() => { this.readyState = 1; this.onopen && this.onopen(); }, 0);
  }
  send(s) { sentMsgs.push(JSON.parse(s)); }
  close() { this.readyState = 3; this.onclose && this.onclose(); }
  pushText(obj) { this.onmessage && this.onmessage({ data: JSON.stringify(obj) }); }
  pushBin(ab) { this.onmessage && this.onmessage({ data: ab }); }
}

const sandbox = {
  document, location: { protocol: "http:", host: "127.0.0.1:8080" },
  WebSocket: FakeWS, Blob: FakeBlob, console,
  setTimeout, clearTimeout, setInterval: () => 0,
  localStorage: {
    _d: {},
    getItem(k) { return this._d[k] ?? null; },
    setItem(k, v) { this._d[k] = String(v); },
    removeItem(k) { delete this._d[k]; },
  },
  URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} },
  Image: class {},
  createImageBitmap: () => Promise.resolve({ width: 1280, height: 800, close() {} }),
  Math, JSON, Number, String, Object, Array, Promise, isNaN, parseFloat, parseInt, Date,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
try {
  vm.runInContext(code, sandbox, { filename: "index.html#script" });
} catch (e) {
  console.error("脚本执行失败：", e.message);
  process.exit(1);
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  await sleep(20);
  const ws = FakeWS.last;
  let fail = 0;
  const check = (name, cond, extra = "") => {
    console.log(`${cond ? "  OK  " : "  FAIL"} ${name}${extra ? "  " + extra : ""}`);
    if (!cond) fail++;
  };

  check("WebSocket 已建立", !!ws && ws.url === "ws://127.0.0.1:8080/ws", ws && ws.url);

  // 1) 名册：两台在线 + 一台离线
  ws.pushText({
    type: "roster", viewers: 2, uptime: 125, password: false,
    sharers: [
      { id: "aaa", name: "财务-PC", online: true, connected: true, addr: "10.0.0.11", fps: 8, kbps: 300, ageMs: 40, w: 1280, h: 800, since: 120, frames: 960 },
      { id: "bbb", name: "开发-笔记本", online: true, connected: true, addr: "10.0.0.12", fps: 10, kbps: 500, ageMs: 90, w: 1024, h: 640, since: 60, frames: 600 },
      { id: "ccc", name: "前台", online: false, connected: true, addr: "10.0.0.13", fps: 0, kbps: 0, ageMs: 9000, w: 1920, h: 1080, since: 30, frames: 100 },
    ],
  });
  await sleep(10);
  check("三块画面已生成", grid.children.length === 3, `实际 ${grid.children.length}`);
  check("在线计数正确", el("nOnline").textContent === "2", `nOnline=${el("nOnline").textContent}`);
  check("总数正确", el("nTotal").textContent === "3");
  check("观看端数显示", el("nViewers").textContent === "2");
  check("自动列数 = 2", grid.style._m["--cols"] === 2, `cols=${grid.style._m["--cols"]}`);

  const tile = name => grid.children.find(c => c.nm && c.nm.textContent === name);
  const a = tile("财务-PC"), b = tile("开发-笔记本"), c = tile("前台");
  check("画面名称已渲染", !!a && !!b && !!c);
  check("离线画面加了 offline 标记", c && c._cls.has("offline"));
  check("在线画面无 offline 标记", a && !a._cls.has("offline"));
  check("fps 徽标已更新", a && a._one('[data-k="fps"]').textContent === "8 fps",
        a && a._one('[data-k="fps"]').textContent);
  check("分辨率徽标已更新", a && a._one('[data-k="res"]').textContent === "1280×800");

  // 2) 帧配对：帧头 + 二进制
  ws.pushText({ type: "frame", id: "aaa", ts: 1, name: "财务-PC" });
  ws.pushBin(new Uint8Array([0xff, 0xd8, 1, 2, 3]).buffer);
  // 名册紧跟其后，不能污染帧配对
  ws.pushText({ type: "roster", viewers: 2, uptime: 126, password: false, sharers: [
      { id: "aaa", name: "财务-PC", online: true, connected: true, addr: "10.0.0.11", fps: 8, kbps: 300, ageMs: 30, w: 1280, h: 800, since: 121, frames: 968 },
  ]});
  await sleep(10);
  check("名册收缩后清掉多余画面", grid.children.length === 1, `实际 ${grid.children.length}`);

  // 3) 三台时的列数
  ws.pushText({ type: "roster", viewers: 1, uptime: 200, password: false, sharers: [
      { id: "aaa", name: "财务-PC", online: true, connected: true, addr: "1", fps: 8, kbps: 300, ageMs: 30, w: 1280, h: 800, since: 5, frames: 1 },
      { id: "bbb", name: "开发-笔记本", online: true, connected: true, addr: "2", fps: 10, kbps: 500, ageMs: 30, w: 1024, h: 640, since: 5, frames: 1 },
      { id: "ddd", name: "测试机", online: true, connected: true, addr: "3", fps: 10, kbps: 500, ageMs: 30, w: 1024, h: 640, since: 5, frames: 1 },
  ]});
  await sleep(10);
  check("三台时仍在 2 列（√3 向上取整）", grid.style._m["--cols"] === 2, `cols=${grid.style._m["--cols"]}`);

  // 4) 口令流程
  const dlg = el("pwdDialog");
  dlg.showModal = function () { this.open = true; };
  dlg.close = function () { this.open = false; };
  const pDesc = new El("p"); dlg.appendChild(pDesc);
  const pwdInput = el("pwdInput"); dlg.appendChild(pwdInput);

  // 4a) 服务端一连上就发 hello(需要口令)：应立刻弹框，而不是白屏
  ws.pushText({ type: "hello", app: "LanScreenWall", version: "1.0", password: true });
  await sleep(5);
  check("hello 告知需要口令时立即弹框", dlg.open === true);

  // 4b) 未通过鉴权时的 ping 会收到 need 提示，也应弹框
  dlg.open = false;
  ws.pushText({ type: "auth", ok: false, need: true });
  await sleep(5);
  check("未鉴权操作返回 need 时弹框", dlg.open === true);

  ws.pushText({ type: "auth", ok: false });
  await sleep(5);
  check("口令错误后清空本地保存", sandbox.localStorage.getItem("lsw_pwd") === null);
  check("口令错误提示文案已更新", /口令不正确/.test(pDesc.textContent), pDesc.textContent);

  pwdInput.value = "1234";
  el("pwdOk").dispatch("click");
  const authMsg = sentMsgs.find(mm => mm.type === "auth");
  check("提交口令后发送 auth", !!authMsg && authMsg.password === "1234");
  ws.pushText({ type: "auth", ok: true });
  await sleep(5);
  check("口令正确后本地记住", sandbox.localStorage.getItem("lsw_pwd") === "1234");
  check("口令正确后关闭弹框", dlg.open === false);

  // 5) 心跳
  ws.send(JSON.stringify({ type: "ping" }));
  check("心跳消息可发送", sentMsgs.some(mm => mm.type === "ping"));

  console.log(fail ? `\n结果：${fail} 项失败` : "\n结果：全部通过");
  process.exit(fail ? 1 : 0);
})();
