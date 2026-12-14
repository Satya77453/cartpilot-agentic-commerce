/* Shared helpers: safe DOM building, API calls, formatting, tiny markdown. */
"use strict";

const CP = {
  token: sessionStorage.getItem("cp_token") || "",
  setToken(t) { this.token = t || ""; t ? sessionStorage.setItem("cp_token", t) : sessionStorage.removeItem("cp_token"); },
};

/** h("div", {class: "x", onclick: fn}, child, "text") - never uses innerHTML for data. */
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "style") el.setAttribute("style", v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

// Every API response carries the server's build. If the server was updated while this tab stayed open,
// reload once so the page never runs old code against a new server.
function checkBuild(res) {
  const now = res.headers.get("X-CartPilot-Build");
  const mine = document.querySelector('meta[name="cp-build"]')?.content;
  if (!now || !mine || now === mine || checkBuild.done) return;
  checkBuild.done = true;
  try { toast("CartPilot was updated, reloading…"); } catch (_) {}
  setTimeout(() => location.reload(), 700);
}

async function api(path, opts = {}) {
  const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
  if (CP.token) headers.Authorization = "Bearer " + CP.token;
  const res = await fetch(path, Object.assign({}, opts, { headers, body: opts.body ? JSON.stringify(opts.body) : undefined }));
  checkBuild(res);
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  if (!res.ok) {
    const err = new Error((data && data.error) || res.statusText);
    err.status = res.status;
    throw err;
  }
  return data;
}

/** POST with Server-Sent Events response. onEvent(eventName, data). */
async function apiStream(path, body, onEvent, signal) {
  const res = await fetch(path, {
    method: "POST", body: JSON.stringify(body), signal,
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + CP.token, Accept: "text/event-stream" },
  });
  if (!res.ok || !res.body) {
    let msg = res.statusText;
    try { msg = (await res.json()).error || msg; } catch (_) {}
    throw new Error(msg);
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      let ev = "message", data = "";
      for (const line of chunk.split("\n")) {
        if (line.startsWith("event:")) ev = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (data) { try { onEvent(ev, JSON.parse(data)); } catch (e) { console.error(e); } }
    }
  }
}

function inr(n) {
  if (n === null || n === undefined || isNaN(n)) return "–";
  return "₹" + Math.round(Number(n)).toLocaleString("en-IN");
}

function fmtDate(iso) {
  if (!iso) return "–";
  const d = new Date(String(iso).slice(0, 10) + "T00:00:00");
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short" });
}

/** Minimal, safe markdown: escapes everything, then supports **bold**, *italic*, bullet lists, line breaks. */
function md(text) {
  const wrap = h("div", { class: "md" });
  const lines = String(text || "").split("\n");
  let list = null;
  const inline = (s) => {
    const frag = document.createDocumentFragment();
    const re = /(\*\*[^*]+\*\*|\*[^*]+\*)/g;
    let last = 0, m;
    while ((m = re.exec(s))) {
      if (m.index > last) frag.append(document.createTextNode(s.slice(last, m.index)));
      const tok = m[0];
      frag.append(tok.startsWith("**") ? h("strong", {}, tok.slice(2, -2)) : h("em", {}, tok.slice(1, -1)));
      last = m.index + tok.length;
    }
    if (last < s.length) frag.append(document.createTextNode(s.slice(last)));
    return frag;
  };
  for (const raw of lines) {
    const line = raw.trimEnd();
    if (/^\s*[-•]\s+/.test(line)) {
      if (!list) { list = h("ul"); wrap.append(list); }
      list.append(h("li", {}, inline(line.replace(/^\s*[-•]\s+/, ""))));
    } else {
      list = null;
      if (line.trim()) wrap.append(h("p", {}, inline(line)));
    }
  }
  return wrap;
}

function toast(text, kind = "info", ms = 5000) {
  const root = document.getElementById("toasts");
  if (!root) return;
  if (kind === "sms") root.querySelectorAll(".toast.sms").forEach((x) => x.remove());   // only the latest passcode matters
  const t = h("div", { class: "toast " + kind }, text);
  root.append(t);
  setTimeout(() => t.classList.add("show"), 10);
  setTimeout(() => { t.classList.remove("show"); setTimeout(() => t.remove(), 400); }, ms);
}

function stars(r) { return "★".repeat(Math.round(r)) + "☆".repeat(5 - Math.round(r)); }
