// Jarvis Bridge: connects Chrome to Rongon's Personal Assistant on this PC (ws://127.0.0.1:8767 only).
// The app sends a request {id, method, params}; we reply {id, ok, result | error}.

const APP_URL = "ws://127.0.0.1:8767";
let ws = null;

function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  try { ws = new WebSocket(APP_URL); } catch (e) { ws = null; return; }
  ws.onopen = () => ws.send(JSON.stringify({ type: "hello", agent: "chrome", version: chrome.runtime.getManifest().version }));
  ws.onmessage = async (ev) => {
    let m;
    try { m = JSON.parse(ev.data); } catch (e) { return; }
    if (m.type === "ping") { ws.send(JSON.stringify({ type: "pong" })); return; }
    if (!m.id) return;
    let res;
    try { res = { ok: true, result: await handle(m.method, m.params || {}) }; }
    catch (e) { res = { ok: false, error: String((e && e.message) || e) }; }
    try { ws.send(JSON.stringify({ id: m.id, ...res })); } catch (e) {}
  };
  ws.onclose = () => { ws = null; setTimeout(connect, 2000); };
  ws.onerror = () => { try { ws.close(); } catch (e) {} };
}
chrome.alarms.create("jarvis-keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(() => connect());
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();

// ---------------- helpers
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function activeTab() {
  const [t] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  return t;
}

async function waitLoad(tabId, ms = 20000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const t = await chrome.tabs.get(tabId);
    if (t.status === "complete") return t;
    await sleep(200);
  }
  return chrome.tabs.get(tabId);
}

async function run(tabId, func, args = []) {
  const [r] = await chrome.scripting.executeScript({ target: { tabId }, func, args });
  return r ? r.result : undefined;
}

async function focusTab(tab) {
  await chrome.tabs.update(tab.id, { active: true });
  await chrome.windows.update(tab.windowId, { focused: true });
}

const AI_SITES = {
  gemini: "https://gemini.google.com/app",
  chatgpt: "https://chatgpt.com/",
  claude: "https://claude.ai/new",
  deepseek: "https://chat.deepseek.com/",
};

// ---------------- page-side functions (run inside the web page)
function pageFirstVideo() {
  const links = document.querySelectorAll("ytd-video-renderer a#video-title, ytd-video-renderer a#thumbnail");
  for (const a of links) {
    const href = a.getAttribute("href") || "";
    if (href.startsWith("/watch") && !a.closest("ytd-ad-slot-renderer")) {
      const r = a.closest("ytd-video-renderer");
      const title = r && r.querySelector("#video-title") ? r.querySelector("#video-title").textContent.trim() : "";
      return { href, title };
    }
  }
  return null;
}

function pageMedia(action) {
  const v = document.querySelector("video");
  if (!v) return "no_video";
  if (action === "play") { v.play(); return "playing"; }
  if (action === "pause") { v.pause(); return "paused"; }
  if (action === "toggle") { if (v.paused) v.play(); else v.pause(); return v.paused ? "paused" : "playing"; }
  if (action === "next") { const b = document.querySelector(".ytp-next-button"); if (b) { b.click(); return "next"; } return "no_next"; }
  if (action === "previous") { history.back(); return "previous"; }
  return "unknown";
}

async function pageAsk(site, text) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const editorSel = {
    gemini: ["rich-textarea .ql-editor", "div.ql-editor[contenteditable='true']"],
    chatgpt: ["#prompt-textarea", "div.ProseMirror[contenteditable='true']", "textarea"],
    claude: ["div.ProseMirror[contenteditable='true']", "[contenteditable='true']"],
    deepseek: ["textarea#chat-input", "textarea"],
  }[site] || [];
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 20 && r.height > 10; };
  let ed = null;
  for (let i = 0; i < 60 && !ed; i++) {
    for (const s of editorSel.concat(["[contenteditable='true']", "textarea"])) {
      const el = [...document.querySelectorAll(s)].find(visible);
      if (el) { ed = el; break; }
    }
    if (!ed) await sleep(250);
  }
  if (!ed) return { sent: false, reason: "chat box not found (are you signed in?)" };
  ed.focus();
  if (ed.tagName === "TEXTAREA") {
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
    setter.call(ed, text);
    ed.dispatchEvent(new Event("input", { bubbles: true }));
  } else {
    document.execCommand("selectAll", false, null);
    document.execCommand("insertText", false, text);
  }
  await sleep(400);
  const sendSel = ["button[aria-label*='Send' i]", "button[data-testid*='send' i]", "button.send-button",
    "div[role='button'][aria-disabled='false']"];
  for (let i = 0; i < 20; i++) {
    for (const s of sendSel) {
      const b = [...document.querySelectorAll(s)].find((x) => visible(x) && !x.disabled && x.getAttribute("aria-disabled") !== "true");
      if (b) { b.click(); return { sent: true }; }
    }
    await sleep(200);
  }
  ed.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
  return { sent: true, how: "enter" };
}

function pageElements() {
  const sel = "a[href], button, input, textarea, select, [role='button'], [role='link'], [role='tab'], [role='menuitem'], " +
    "[role='checkbox'], [role='option'], [contenteditable='true'], [onclick], summary";
  const out = [];
  let n = 0;
  document.querySelectorAll("[data-jarvis-id]").forEach((e) => e.removeAttribute("data-jarvis-id"));
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) continue;
    const st = getComputedStyle(el);
    if (st.visibility === "hidden" || st.display === "none" || st.opacity === "0") continue;
    const id = "w" + (++n);
    el.setAttribute("data-jarvis-id", id);
    const text = (el.getAttribute("aria-label") || el.innerText || el.value || el.placeholder || el.title || el.alt || "")
      .replace(/\s+/g, " ").trim().slice(0, 80);
    const item = { id, tag: el.tagName.toLowerCase(), text };
    if (el.type) item.type = el.type;
    if (el.getAttribute("role")) item.role = el.getAttribute("role");
    if (el.href) item.href = String(el.href).slice(0, 120);
    if (el.type === "password") item.text = "(password box)";
    out.push(item);
    if (n >= 200) break;
  }
  return { url: location.href, title: document.title, elements: out };
}

function pageClick(id) {
  const el = document.querySelector(`[data-jarvis-id='${id}']`);
  if (!el) return "not_found";
  el.scrollIntoView({ block: "center" });
  el.click();
  return "clicked";
}

function pageType(id, text, submit) {
  const el = document.querySelector(`[data-jarvis-id='${id}']`);
  if (!el) return "not_found";
  if (el.type === "password") return "password_refused";
  el.focus();
  if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
    const proto = el.tagName === "INPUT" ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  } else {
    document.execCommand("insertText", false, text);
  }
  if (submit) {
    el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
    if (el.form) { try { el.form.requestSubmit(); } catch (e) {} }
  }
  return "typed";
}

function pageScroll(dy) { window.scrollBy({ top: dy, behavior: "instant" }); return window.scrollY; }

// ---------------- requests from the app
async function handle(method, p) {
  switch (method) {
    case "ping": return "pong";
    case "open_tab": {
      const t = await chrome.tabs.create({ url: p.url, active: !!p.active });
      return { tabId: t.id };
    }
    case "close_tab": {
      const t = await activeTab();
      if (t) await chrome.tabs.remove(t.id);
      return "closed";
    }
    case "active_tab": {
      const t = await activeTab();
      return t ? { id: t.id, url: t.url, title: t.title } : null;
    }
    case "navigate": {
      const t = await activeTab();
      await chrome.tabs.update(t.id, { url: p.url });
      await waitLoad(t.id);
      return "ok";
    }
    case "youtube_play": {
      const url = "https://www.youtube.com/results?search_query=" + encodeURIComponent(p.query);
      const t = await chrome.tabs.create({ url, active: true });
      await chrome.windows.update(t.windowId, { focused: true });
      await waitLoad(t.id);
      let v = null;
      for (let i = 0; i < 30 && !v; i++) { v = await run(t.id, pageFirstVideo); if (!v) await sleep(300); }
      if (!v) return { played: false, reason: "no video found" };
      await chrome.tabs.update(t.id, { url: "https://www.youtube.com" + v.href });
      return { played: true, title: v.title };
    }
    case "media": {
      const tabs = await chrome.tabs.query({ url: ["*://*.youtube.com/watch*", "*://music.youtube.com/*"] });
      if (!tabs.length) return "no_tab";
      const t = tabs.find((x) => x.audible) || tabs[tabs.length - 1];
      return run(t.id, pageMedia, [p.action]);
    }
    case "ask_ai": {
      const url = AI_SITES[p.site];
      if (!url) throw new Error("unknown site " + p.site);
      const t = await chrome.tabs.create({ url, active: true });
      await chrome.windows.update(t.windowId, { focused: true });
      await waitLoad(t.id);
      await sleep(800);
      return run(t.id, pageAsk, [p.site, p.text]);
    }
    case "page_elements": {
      const t = await activeTab();
      if (!t || !/^https?:/.test(t.url || "")) return { url: t ? t.url : "", title: t ? t.title : "", elements: [] };
      return run(t.id, pageElements);
    }
    case "page_click": { const t = await activeTab(); const r = await run(t.id, pageClick, [p.id]); await sleep(600); return r; }
    case "page_type": { const t = await activeTab(); return run(t.id, pageType, [p.id, p.text, !!p.submit]); }
    case "page_scroll": { const t = await activeTab(); return run(t.id, pageScroll, [p.dy || 600]); }
    case "page_back": { const t = await activeTab(); await chrome.tabs.goBack(t.id); return "ok"; }
    default: throw new Error("unknown method " + method);
  }
}
