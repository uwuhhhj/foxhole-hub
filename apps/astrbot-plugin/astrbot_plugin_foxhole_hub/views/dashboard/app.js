// 后勤播报运行看板：通过 AstrBot 注入的 AstrBotPluginView 调用插件接口。
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const REASONS = { daily: "定时播报", urgent: "新增一级缺货", change: "需求变化", manual: "手动推送" };
const KINDS = [
  ["all", "全部"],
  ["push", "推送"],
  ["send", "发送"],
  ["error", "错误"],
  ["tick", "轮询"],
  ["sub", "订阅"],
];
const PRIOS = { 1: "一级", 2: "二级", 3: "三级" };

let state = null;
let filter = "all";
let busy = false;

// ---------- 小工具 ----------

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

function svg(tag, attrs, text) {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, String(v));
  if (text !== undefined) n.textContent = text;
  return n;
}

// 时间一律按插件设置的时区显示，与群里的定时播报一致。
function zoned(iso) {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return null;
  return new Date(t + (state ? state.utc_offset : 8) * 3600e3);
}
const pad = (n) => String(n).padStart(2, "0");
function hm(iso) {
  const d = zoned(iso);
  return d ? `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}` : "—";
}
function hms(iso) {
  const d = zoned(iso);
  return d ? `${hm(iso)}:${pad(d.getUTCSeconds())}` : "—";
}
function day(iso) {
  const d = zoned(iso);
  return d ? `${d.getUTCMonth() + 1} 月 ${d.getUTCDate()} 日` : "";
}
function full(iso) {
  return iso ? `${day(iso)} ${hm(iso)}` : "—";
}
function span(ms) {
  const s = Math.max(0, Math.round(Math.abs(ms) / 1000));
  if (s < 60) return `${s} 秒`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} 分钟`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h} 小时 ${m % 60} 分` : `${h} 小时`;
}
function until(iso) {
  if (!iso) return "—";
  const ms = Date.parse(iso) - Date.now();
  return ms <= 0 ? "即将" : span(ms) + "后";
}
function ago(iso) {
  if (!iso) return "";
  return span(Date.now() - Date.parse(iso)) + "前";
}
function sessionLabel(s) {
  const type = { GroupMessage: "群聊", FriendMessage: "私聊" }[s.type] || s.type || "会话";
  return `${type} ${s.session}`;
}

// 插件页面在沙箱 iframe 里，confirm() 会被直接拒绝，改为 4 秒内再点一次确认。
function twice(button, ask, fn) {
  let armed = 0;
  const label = button.textContent;
  button.addEventListener("click", () => {
    if (armed) {
      clearTimeout(armed);
      armed = 0;
      button.textContent = label;
      fn();
      return;
    }
    button.textContent = ask;
    armed = setTimeout(() => {
      armed = 0;
      button.textContent = label;
    }, 4000);
  });
}

function toast(text) {
  const t = el("div", "fh-toast", text);
  document.body.append(t);
  setTimeout(() => t.remove(), 4000);
}

// ---------- 渲染 ----------

function renderAlerts(s) {
  const box = $("alerts");
  box.replaceChildren();
  const add = (level, title, text) => {
    const a = el("div", `fh-alert fh-is-${level}`);
    a.append(el("strong", "", title), document.createTextNode(text));
    box.append(a);
  };
  if (!s.configured) add("bad", "未配置", "请在插件配置里填写 Hub 网址和机器人令牌。");
  if (!s.running) add("bad", "轮询未运行", "后台任务已停止，请在 AstrBot 中重载插件。");
  if (s.hub && s.hub.ok === false) add("bad", "读取 Hub 失败", s.hub.error || "");
  if (!s.subscribers.length)
    add("warn", "没有订阅会话", "在需要接收推送的群里发送 /后勤订阅。");
  if (!s.settings.times.length && !s.settings.bad_times.length)
    add("info", "没有定时播报", "插件配置的「每日定时播报」为空，只会在需求变化时推送。");
  if (s.settings.bad_times.length)
    add("bad", "无法识别的播报时间", `${s.settings.bad_times.join("、")}，请改成 09:00 这样的格式。`);
  if (!s.settings.push_on_change && !s.settings.times.length)
    add("warn", "不会主动推送", "既没有定时播报，也关闭了需求变化推送。");
  const limited = s.subscribers.filter((x) => x.limited);
  if (limited.length)
    add(
      "warn",
      "QQ 官方机器人",
      `${limited.length} 个会话来自 QQ 官方机器人。平台对主动消息有严格限制，群里需开启「机器人主动在群聊内发言」，失败原因见下面的发送记录。`
    );
  const failed = s.subscribers.filter((x) => x.last && !x.last.ok);
  if (failed.length) add("bad", "最近发送失败", `${failed.length} 个会话最近一次推送没有发出去。`);
}

function renderKpis(s) {
  const hub = $("hub-state");
  if (!s.hub || !s.hub.at) {
    hub.textContent = "尚未读取";
    hub.className = "fh-big";
    $("hub-detail").textContent = "";
  } else {
    hub.textContent = s.hub.ok ? "正常" : "失败";
    hub.className = `fh-big ${s.hub.ok ? "fh-is-ok" : "fh-is-bad"}`;
    $("hub-detail").textContent = `${hms(s.hub.at)} 读取 · ${ago(s.hub.at)}`;
  }
  $("tick-detail").textContent = `每 ${s.settings.poll_minutes} 分钟${s.next_tick ? ` · ${hm(s.next_tick)}` : ""}`;
  $("daily-detail").textContent = s.settings.times.length
    ? s.settings.times.join("、") + (s.settings.next_daily ? ` · ${full(s.settings.next_daily)}` : "")
    : "未设置";
  const p = s.pusher;
  $("last-push").textContent = p.last_push ? hm(p.last_push) : "还没有";
  let detail = p.last_push ? `${day(p.last_push)} · ${ago(p.last_push)}` : "";
  if (p.cooldown_until && s.settings.push_on_change && Date.parse(p.cooldown_until) > Date.now())
    detail += ` · 冷却到 ${hm(p.cooldown_until)}`;
  $("push-detail").textContent = detail;
  tickCountdowns();
}

function tickCountdowns() {
  if (!state) return;
  $("next-tick").textContent = state.running ? until(state.next_tick) : "已停止";
  $("next-daily").textContent = state.settings.next_daily ? until(state.settings.next_daily) : "—";
}

function renderWhy(s) {
  const w = $("why");
  w.replaceChildren();
  w.append(el("b", "", "最近一次判断："), document.createTextNode(s.pusher.why || "还没有轮询过"));
}

// 24 小时轴：过去 18 小时到未来 6 小时。
function renderAxis(s) {
  const box = $("axis");
  const W = Math.max(320, box.clientWidth || 800);
  const H = 96;
  const L = 8;
  const R = W - 8;
  const now = Date.now();
  const t0 = now - 18 * 3600e3;
  const t1 = now + 6 * 3600e3;
  const x = (t) => L + ((t - t0) / (t1 - t0)) * (R - L);
  const base = 62;
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "过去 18 小时到未来 6 小时的轮询与推送" });

  root.append(svg("rect", { class: "ax-future", x: x(now), y: 8, width: R - x(now), height: base - 8 }));
  // 整点刻度，按插件时区。
  const off = s.utc_offset * 3600e3;
  const firstHour = Math.ceil((t0 + off) / 3600e3) * 3600e3 - off;
  for (let t = firstHour; t <= t1; t += 3600e3) {
    const h = new Date(t + off).getUTCHours();
    const major = h % 3 === 0;
    root.append(svg("line", { class: "ax-grid", x1: x(t), x2: x(t), y1: major ? 14 : base - 6, y2: base }));
    if (major) root.append(svg("text", { class: "ax-label", x: x(t), y: base + 16, "text-anchor": "middle" }, `${pad(h)}:00`));
  }
  root.append(svg("line", { class: "ax-base", x1: L, x2: R, y1: base, y2: base }));

  // 定时播报：在轴范围内的每个时间点。
  for (const tm of s.settings.times) {
    const [h, m] = tm.split(":").map(Number);
    const today = new Date(now + off);
    const anchor = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate(), h, m) - off;
    for (const t of [anchor - 864e5, anchor, anchor + 864e5]) {
      if (t < t0 || t > t1) continue;
      root.append(svg("line", { class: "ax-daily", x1: x(t), x2: x(t), y1: 10, y2: base }));
      root.append(svg("text", { class: "ax-daily-label", x: x(t) + 3, y: 20 }, tm));
    }
  }

  // 轮询点。
  for (const k of s.ticks) {
    const t = Date.parse(k.at);
    if (t < t0) continue;
    const c = svg("circle", { class: `ax-tick${k.ok ? "" : " ax-fail"}`, cx: x(t), cy: base, r: 3 });
    c.append(svg("title", {}, `${hms(k.at)} ${k.ok ? "轮询" : "读取 Hub 失败"}${k.push ? " · 推送" : ""}`));
    root.append(c);
  }
  // 推送（含手动）。
  for (const e of s.events) {
    if (e.kind !== "push") continue;
    const t = Date.parse(e.at);
    if (t < t0) continue;
    const cls = { daily: " ax-daily-push", urgent: " ax-urgent", manual: " ax-manual" }[e.reason] || "";
    const r = svg("rect", { class: `ax-push${cls}`, x: x(t) - 2, y: 28, width: 4, height: base - 28, rx: 2 });
    r.append(svg("title", {}, `${hms(e.at)} ${REASONS[e.reason] || "推送"}：${e.text}`));
    root.append(r);
  }
  root.append(svg("line", { class: "ax-now", x1: x(now), x2: x(now), y1: 6, y2: base + 4 }));
  root.append(svg("text", { class: "ax-now-label", x: x(now), y: H - 2, "text-anchor": "middle" }, "现在"));
  box.replaceChildren(root);
}

function renderSubs(s) {
  $("sub-count").textContent = s.subscribers.length;
  const ul = $("subs");
  ul.replaceChildren();
  if (!s.subscribers.length) {
    ul.append(el("li", "fh-empty", "还没有会话订阅。在群里发送 /后勤订阅。"));
    return;
  }
  for (const sub of s.subscribers) {
    const li = el("li");
    const info = el("div");
    info.append(el("div", "fh-sess", sessionLabel(sub)));
    const tags = el("div", "fh-tags");
    tags.append(el("span", "fh-tag", `平台 ${sub.platform}`));
    if (sub.adapter) tags.append(el("span", `fh-tag${sub.limited ? " fh-is-warn" : ""}`, sub.adapter));
    else tags.append(el("span", "fh-tag fh-is-bad", "平台未运行"));
    if (sub.last)
      tags.append(
        el("span", `fh-tag ${sub.last.ok ? "fh-is-ok" : "fh-is-bad"}`, `${sub.last.ok ? "上次发送成功" : "上次发送失败"} ${full(sub.last.at)}`)
      );
    else tags.append(el("span", "fh-tag", "还没推送过"));
    info.append(tags);
    const btns = el("div", "fh-sub-btns");
    const test = el("button", "fh-btn fh-mini", "测试推送");
    test.type = "button";
    test.addEventListener("click", () => act(test, () => bridge.apiPost("push", { umo: sub.umo }), true));
    const rm = el("button", "fh-btn fh-mini fh-danger", "移除");
    rm.type = "button";
    twice(rm, "确认移除？", () => act(rm, () => bridge.apiPost("unsubscribe", { umo: sub.umo })));
    btns.append(test, rm);
    li.append(info, btns);
    if (sub.last && !sub.last.ok && sub.last.error) li.append(el("div", "fh-sub-err", sub.last.error));
    ul.append(li);
  }
}

function itemRow(name, prio, qty) {
  const li = el("li");
  const n = el("span", "fh-name");
  if (PRIOS[prio]) n.append(el("span", `fh-prio fh-p${prio}`, PRIOS[prio]));
  n.append(document.createTextNode(name));
  n.title = name;
  li.append(n, el("span", "fh-qty", qty));
  return li;
}

function renderSnap(s) {
  const snap = s.snapshot;
  const make = $("make");
  const ship = $("ship");
  make.replaceChildren();
  ship.replaceChildren();
  if (!snap) {
    $("snap-meta").textContent = "尚未读取";
    $("make-count").textContent = $("ship-count").textContent = "0";
    return;
  }
  const meta = [];
  if (snap.war_day) meta.push(`战争第 ${snap.war_day} 天`);
  if (snap.templates.length) meta.push(snap.templates.join("、"));
  if (snap.generated_at) meta.push(`${hm(snap.generated_at)} 计算`);
  $("snap-meta").textContent = meta.join(" · ");
  $("make-count").textContent = snap.make_count;
  $("ship-count").textContent = snap.ship_count;
  for (const r of snap.make) make.append(itemRow(r.name, r.prio, `缺 ${r.short} ${r.unit}`));
  for (const r of snap.ship) {
    const q = r.ship ? `运 ${r.ship} ${r.unit}` : `后方缺 ${r.missing} ${r.unit}`;
    ship.append(itemRow(r.name, r.prio, q));
  }
  if (!snap.make.length) make.append(el("li", "fh-empty", "无"));
  if (!snap.ship.length) ship.append(el("li", "fh-empty", "无"));
  if (snap.make_count > snap.make.length) make.append(el("li", "fh-empty", `另有 ${snap.make_count - snap.make.length} 项`));
  if (snap.ship_count > snap.ship.length) ship.append(el("li", "fh-empty", `另有 ${snap.ship_count - snap.ship.length} 项`));
}

function renderFilters() {
  const box = $("filters");
  box.replaceChildren();
  for (const [k, label] of KINDS) {
    const b = el("button", "fh-chip", label);
    b.type = "button";
    b.setAttribute("aria-pressed", String(filter === k));
    b.addEventListener("click", () => {
      filter = k;
      renderFilters();
      renderEvents(state);
    });
    box.append(b);
  }
}

function matches(e) {
  if (filter === "all") return true;
  if (filter === "error") return e.kind === "error" || (e.kind === "send" && !e.ok);
  if (filter === "tick") return e.kind === "tick" || e.kind === "manual" || e.kind === "start";
  return e.kind === filter;
}

function renderEvents(s) {
  const ol = $("events");
  ol.replaceChildren();
  const list = s.events.filter(matches).reverse();
  if (!list.length) {
    ol.append(el("li", "fh-empty", "没有记录"));
    return;
  }
  const sessions = Object.fromEntries(s.subscribers.map((x) => [x.umo, sessionLabel(x)]));
  let lastDay = "";
  for (const e of list) {
    const d = day(e.at);
    if (d !== lastDay) {
      ol.append(el("li", "fh-day", d));
      lastDay = d;
    }
    const bad = e.kind === "error" || (e.kind === "send" && !e.ok);
    const li = el("li", `fh-ev k-${e.kind}${bad ? " fh-is-bad" : ""}`);
    const t = el("time", "", hms(e.at));
    t.dateTime = e.at;
    const body = el("div");
    body.append(el("div", "fh-ev-text", e.text));
    const sub = [];
    if (e.umo) sub.push(sessions[e.umo] || e.umo);
    if (e.kind === "push" && e.make !== undefined) sub.push(`缺货 ${e.make} 项，待运 ${e.ship} 项`);
    if (e.error) sub.push(e.error);
    if (sub.length) body.append(el("div", "fh-ev-sub", sub.join(" · ")));
    li.append(t, body);
    ol.append(li);
  }
}

function renderSettings(s) {
  const dl = $("settings");
  dl.replaceChildren();
  const st = s.settings;
  const rows = [
    ["Hub 网址", s.hub_url || "未填写"],
    ["轮询间隔", `${st.poll_minutes} 分钟`],
    ["每日定时播报", st.times.join("、") || "未设置"],
    ["时区", `UTC${s.utc_offset >= 0 ? "+" : ""}${s.utc_offset}`],
    ["需求变化时推送", st.push_on_change ? `开启，冷却 ${st.cooldown_minutes} 分钟` : "关闭"],
    ["推送范围", st.min_prio ? `一级到${PRIOS[st.min_prio] || st.min_prio + " 级"}` : "全部物资"],
    ["发送形式", st.send_image ? "图片（失败改文字）" : "文字"],
  ];
  for (const [k, v] of rows) dl.append(el("dt", "", k), el("dd", "", v));
}

function render(s) {
  state = s;
  $("meta").textContent = `插件时间 ${full(s.now)} · 每 15 秒自动刷新`;
  renderAlerts(s);
  renderKpis(s);
  renderWhy(s);
  renderAxis(s);
  renderSubs(s);
  renderSnap(s);
  renderEvents(s);
  renderSettings(s);
}

// ---------- 交互 ----------

async function load() {
  try {
    render(await bridge.apiGet("status"));
  } catch (err) {
    $("meta").textContent = `读取失败：${err.message || err}`;
  }
}

async function act(button, call, isPush) {
  if (busy) return;
  busy = true;
  const buttons = document.querySelectorAll("button.fh-btn");
  buttons.forEach((b) => (b.disabled = true));
  try {
    const res = await call();
    if (isPush) {
      if (!res.ok) toast(`没有推送：${res.message || "未知原因"}`);
      else {
        const bad = res.results.filter((r) => !r.ok);
        toast(bad.length ? `${bad.length} 个会话发送失败：${bad[0].error}` : `已发送到 ${res.results.length} 个会话`);
      }
      if (res.status) render(res.status);
      else await load();
    } else {
      render(res);
    }
  } catch (err) {
    toast(`操作失败：${err.message || err}`);
  } finally {
    busy = false;
    buttons.forEach((b) => (b.disabled = false));
  }
}

if (!bridge) {
  $("meta").textContent = "请在 AstrBot 管理面板的插件页面里打开本看板。";
} else {
  await bridge.ready();
  renderFilters();
  $("refresh").addEventListener("click", () => act($("refresh"), () => bridge.apiGet("status")));
  $("check").addEventListener("click", () => act($("check"), () => bridge.apiPost("check", {})));
  twice($("push-all"), "再点一次确认推送", () => act($("push-all"), () => bridge.apiPost("push", {}), true));
  await load();
  setInterval(() => {
    if (!busy) load();
  }, 15000);
  setInterval(tickCountdowns, 1000);
  window.addEventListener("resize", () => state && renderAxis(state));
}
