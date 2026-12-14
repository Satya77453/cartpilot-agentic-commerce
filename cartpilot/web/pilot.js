/* CartPilot assistant: a floating orb at the bottom-right of every store page that opens the agent panel
   (chat + live mode + agent picker), so shoppers talk to the agent without leaving the page they are on.
   The full-screen chat (#/chat) shows the same conversations. */
"use strict";

const Pilot = {
  root: null, panel: null, body: null, thread: null, composer: null, orb: null, tip: null, agents: [], openState: false,
  orders: null,

  // ------------------------------------------------------------------ setup
  init() {
    if (this.root) this.root.remove();
    this.agents = [];
    this.orders = null;
    S.agentId = local.get("agent", "cartpilot");
    this.orb = h("button", { class: "pilot-orb", "aria-label": "Open the CartPilot assistant", title: "Ask CartPilot" },
      h("span", { class: "orb-core" }, h("span", { class: "orb-shine" }), h("span", { class: "orb-dots" }, h("i"), h("i"), h("i"))),
      h("span", { class: "orb-ring" }), h("span", { class: "orb-badge", hidden: true }));
    this.orb.addEventListener("click", () => this.show());
    this.tip = h("div", { class: "pilot-tip", hidden: true },
      ico("spark", 16), h("span", { class: "tip-text" }, ""),
      h("button", { class: "tip-x", "aria-label": "Dismiss", onclick: (e) => { e.stopPropagation(); this.hideTip(true); } }, ico("close", 14)));
    this.tip.addEventListener("click", () => { const q = this._tipPrompt; this._tipPrompt = null; this.hideTip(); if (q) ask(q); else this.show(); });
    this.panel = h("section", { class: "pilot", hidden: true, "aria-label": "CartPilot assistant", role: "dialog" });
    this.root = h("div", { class: "pilot-root" }, this.tip, this.orb, this.panel);
    document.body.append(this.root);
    this.size = { mode: local.get("pilot_mode", "auto"), w: Number(local.get("pilot_w", 0)) || 0, h: Number(local.get("pilot_h", 0)) || 0 };
    this.wide = false;
    if (!this._onResize) { this._onResize = () => this.applySize(); window.addEventListener("resize", this._onResize); }
    this.build();
    this.loadAgents();
    setTimeout(() => this.showTip(), 1600);
  },

  // Also called by the live sync when an operator creates, edits or retires an agent in the console.
  loadAgents() {
    return call("/api/agents").then((r) => {
      this.agents = r.agents || [];
      if (!this.agents.some((a) => a.id === S.agentId)) S.agentId = "cartpilot";
      this.renderHead();
      if (this.isWelcome()) this.renderWelcome();
    }).catch(() => {});
  },

  agent() { return this.agents.find((a) => a.id === S.agentId) || this.agents[0] || { id: "cartpilot", name: "CartPilot", icon: "🧭", color: "#5b3df5", tagline: "Your all-round shopping agent", skills: ["search", "cart", "checkout", "post_purchase"] }; },

  showTip() {
    this._tipPrompt = null;
    if (this.openState || sessionStorage.getItem("cp_tip_closed") || !S.profile) return;
    const hr = new Date().getHours();
    const lines = [`Hi ${first(S.profile.name)}! What can I find for you today?`, "Tell me your budget, I'll do the legwork",
      hr >= 18 ? "Tonight's deals are live. Want me to look?" : "Want me to shop while you watch?"];
    this.tip.querySelector(".tip-text").textContent = lines[Math.floor(Math.random() * lines.length)];
    this.tip.hidden = false;
  },
  hideTip(forever) { if (!this.tip) return; this.tip.hidden = true; if (forever) sessionStorage.setItem("cp_tip_closed", "1"); },

  build() {
    this.head = h("div", { class: "pl-head" });
    this.thread = h("div", { class: "thread pl-thread", "aria-live": "polite" });
    this.body = h("div", { class: "pl-body" }, this.thread);
    this.controls = h("div", { class: "pl-live-bar", hidden: true });
    this.composer = composer({ compact: true });
    const grip = h("div", { class: "pl-grip", title: "Drag to resize · double-click to fit automatically", "aria-hidden": "true" }, ico("grip", 14));
    grip.addEventListener("pointerdown", (e) => this.startResize(e));
    grip.addEventListener("dblclick", () => this.setMode("auto"));
    this.panel.replaceChildren(grip, this.head, this.body, this.controls,
      h("div", { class: "pl-foot" }, this.composer,
        h("div", { class: "pl-note" }, "CartPilot is AI and can make mistakes. You approve every payment.")));
    this.renderHead();
    this.applySize();
  },

  // ------------------------------------------------------------------ size: fits its content, or the size you drag
  /** auto: grows with the conversation and widens for wide answers (tables, carousels); large: roomy; custom: dragged. */
  applySize() {
    if (!this.panel) return;
    const vw = window.innerWidth, vh = window.innerHeight;
    const st = this.panel.style;
    if (vw <= 700) { st.width = ""; st.height = ""; st.maxHeight = ""; st.minHeight = ""; this.panel.classList.remove("auto-h"); document.documentElement.style.removeProperty("--pilot-w"); return; }
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    // never cover the header or the department bar: the account menu, cart and categories stay clickable
    const bars = [document.querySelector(".topnav"), document.getElementById("catbar")].filter((x) => x && x.offsetParent !== null);
    const top = Math.max(56, ...bars.map((x) => x.getBoundingClientRect().bottom)) + 10;
    const maxH = Math.max(380, vh - top - 24);
    let w, ht = null;
    if (this.size.mode === "large") { w = clamp(Math.round(vw * 0.42), 520, 780); ht = maxH; }
    else if (this.size.mode === "custom") { w = clamp(this.size.w || 420, 360, vw - 48); ht = clamp(this.size.h || 640, 380, maxH); }
    else { w = Math.min(this.wide ? 580 : 430, vw - 48); }
    w = Math.min(w, vw - 48);
    st.width = w + "px";
    st.height = ht ? ht + "px" : "";
    st.maxHeight = maxH + "px";
    st.minHeight = ht ? "" : Math.min(560, maxH) + "px";
    this.panel.classList.toggle("auto-h", !ht);
    this.panel.dataset.mode = this.size.mode;
    document.documentElement.style.setProperty("--pilot-w", w + "px");
    const btn = this.head && this.head.querySelector(".pl-size");
    if (btn) { btn.replaceChildren(ico(this.size.mode === "large" ? "collapse" : "expand", 18)); btn.title = this.size.mode === "large" ? "Fit to content" : "Make the assistant bigger"; }
  },

  setMode(mode) {
    this.size.mode = mode;
    local.set("pilot_mode", mode);
    this.applySize();
    this.scroll(false);
  },

  /** Widen automatically for answers that need room: comparison tables, review summaries, product carousels. */
  autoFit() {
    const last = [...this.thread.querySelectorAll(".msg.bot")].pop();
    const wide = !!(last && last.querySelector(".compare-table, .cmp-table, .rv-card, .reviews-card, table, .carousel-track .pcard:nth-child(3)"));
    if (wide !== this.wide) { this.wide = wide; this.applySize(); }
  },

  startResize(e) {
    if (window.innerWidth <= 700) return;
    e.preventDefault();
    const r = this.panel.getBoundingClientRect();
    const x0 = e.clientX, y0 = e.clientY, w0 = r.width, h0 = r.height;
    this.panel.classList.add("resizing");
    const move = (ev) => {
      this.size = { mode: "custom", w: Math.round(w0 + (x0 - ev.clientX)), h: Math.round(h0 + (y0 - ev.clientY)) };
      this.applySize();
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      this.panel.classList.remove("resizing");
      if (this.size.mode === "custom") { local.set("pilot_mode", "custom"); local.set("pilot_w", this.size.w); local.set("pilot_h", this.size.h); }
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  },

  /** The shopper went back to the store (account, orders, a department): tuck the panel into the orb. While the
      agent is still working it stays open instead - the header menus then float above it. */
  yieldTo() {
    if (!this.openState) return;
    if (S.busy || (window.Live && (Live.busy || Live.running))) return;
    this.hide();
  },

  /** Switch agent after a hand-off (the note in the message explains why). */
  adopt(to) {
    if (!to || to.id === S.agentId) return;
    S.agentId = to.id;
    local.set("agent", to.id);
    this.renderHead();
  },

  renderHead() {
    if (!this.head) return;
    const a = this.agent();
    const live = !!S.liveMode;
    const seg = h("div", { class: "pl-seg", role: "tablist", "aria-label": "Mode" },
      h("button", { class: live ? "" : "on", role: "tab", "aria-selected": String(!live), title: "Chat with the agent",
        onclick: () => Live.enable(false) }, ico("chat", 14), "Chat"),
      h("button", { class: live ? "on" : "", role: "tab", "aria-selected": String(live), title: "Watch the agent shop on the store, step by step",
        onclick: () => Live.enable(true) }, ico("eye", 14), "Live"));
    const picker = h("button", { class: "pl-agent", title: "Switch agent", "aria-haspopup": "true", onclick: (e) => { e.stopPropagation(); this.openPicker(); } },
      h("span", { class: "pl-agent-ico", style: `background:${a.color || "#5b3df5"}` }, a.icon || "🧭"),
      h("span", { class: "pl-agent-txt" }, h("b", {}, a.name), h("small", {}, live ? "Live actions · local catalog" : (a.tagline || ""))),
      ico("chevronDown", 16));
    const more = h("button", { class: "pl-icon", title: "More", "aria-label": "More options", onclick: (e) => { e.stopPropagation(); this.openMenu(e.currentTarget); } }, ico("more", 20));
    const close = h("button", { class: "pl-icon", title: "Minimise", "aria-label": "Minimise assistant", onclick: () => this.hide() }, ico("close", 20));
    const size = h("button", { class: "pl-icon pl-size", "aria-label": "Resize assistant", onclick: () => this.setMode(this.size && this.size.mode === "large" ? "auto" : "large") }, ico("expand", 18));
    this.head.replaceChildren(a.id === "cartpilot" ? h("div", { class: "pl-orb-mini" }) : h("span", { class: "pl-agent-ico lg", style: `background:${a.color || "#5b3df5"}` }, a.icon || "🤖"), picker, seg, size, more, close);
    if (this.size) this.applySize();
    this.panel.style.setProperty("--agent", a.color || "#5b3df5");
  },

  openPicker() {
    this.closePops();
    const pop = h("div", { class: "pl-pop pl-picker" },
      h("div", { class: "pl-pop-title" }, "Choose an agent"),
      this.agents.map((a) => h("button", { class: "pl-agent-row" + (a.id === S.agentId ? " on" : ""), onclick: () => { this.setAgent(a.id); this.closePops(); } },
        h("span", { class: "pl-agent-ico", style: `background:${a.color || "#5b3df5"}` }, a.icon || "🤖"),
        h("span", { class: "grow" }, h("b", {}, a.name, a.builtin ? h("span", { class: "tagchip" }, "Default") : null),
          h("small", {}, a.tagline || ""),
          h("span", { class: "pl-skills" }, (a.skills || []).map((s) => h("i", {}, SKILL_LABEL[s] || s)),
            (a.categories || []).length ? h("i", { class: "scope" }, (a.categories || []).map((c) => (S.store && (S.store.departments || []).find((d) => d.id === c) || { label: c }).label).join(", ")) : null,
            a.max_order_value ? h("i", { class: "cap" }, "up to " + inr(a.max_order_value)) : null)),
        a.id === S.agentId ? ico("check", 18) : null)),
      h("div", { class: "pl-pop-foot small muted" }, "Agents are created by the store team in the operations console. Each one can only use the skills shown."));
    this.panel.append(pop);
    setTimeout(() => document.addEventListener("click", this._closer = (e) => { if (!pop.contains(e.target)) this.closePops(); }), 0);
  },

  openMenu(anchor) {
    this.closePops();
    const pop = h("div", { class: "pl-pop pl-menu" },
      h("button", { onclick: () => { this.closePops(); this.newChat(); } }, ico("plus", 16), "New conversation"),
      h("button", { onclick: () => { this.closePops(); this.hide(); nav(S.chatId ? "#/chat/" + S.chatId : "#/chat"); } }, ico("expand", 16), "Open full screen"),
      h("button", { onclick: () => { Voice.replies = !Voice.replies; this.closePops(); toast(Voice.replies ? "Voice replies on" : "Voice replies off", "info", 1600); } },
        ico(Voice.replies ? "mute" : "volume", 16), Voice.replies ? "Turn voice replies off" : "Read replies aloud"),
      h("button", { onclick: () => { Voice.lang = Voice.lang === "hi-IN" ? "en-IN" : "hi-IN"; this.closePops(); toast(Voice.lang === "hi-IN" ? "Voice: Hindi (हिन्दी)" : "Voice: English (India)", "info", 1600); } },
        ico("globe", 16), Voice.lang === "hi-IN" ? "Voice language: English" : "Voice language: हिन्दी"),
      h("a", { href: "#/connectors", onclick: () => this.closePops() }, ico("plug", 16), `Connectors (${S.connectors.connectors.length - S.disabled.size} on)`));
    this.panel.append(pop);
    setTimeout(() => document.addEventListener("click", this._closer = (e) => { if (!pop.contains(e.target)) this.closePops(); }), 0);
  },

  closePops() {
    this.panel.querySelectorAll(".pl-pop").forEach((p) => p.remove());
    if (this._closer) { document.removeEventListener("click", this._closer); this._closer = null; }
  },

  setAgent(id) {
    this.closePops();
    if (id === S.agentId) return;
    S.agentId = id;
    local.set("agent", id);
    this.renderHead();
    const a = this.agent();
    if (this.isWelcome()) this.renderWelcome();
    else this.thread.append(h("div", { class: "pl-switch" }, h("span", { class: "pl-agent-ico sm", style: `background:${a.color}` }, a.icon), `You're now talking to ${a.name}`));
    this.scroll();
    toast(`${a.icon} ${a.name}: ${a.tagline || "ready"}`, "info", 2200);
  },

  // ------------------------------------------------------------------ open / close
  show() {
    if (!this.panel || !this.root || !this.root.isConnected) return;
    if ((location.hash || "").startsWith("#/chat")) { nav("#/home"); }
    this.hideTip(false);
    this.openState = true;
    this.panel.hidden = false;
    this.orb.classList.add("hidden");
    this.orb.classList.remove("working");
    this.orb.querySelector(".orb-badge").hidden = true;
    document.body.classList.add("pilot-open");
    this.applySize();
    this.attach();
    if (!this.thread.children.length || this.renderedChat !== S.chatId) this.renderThread();
    requestAnimationFrame(() => this.panel.classList.add("in"));
    setTimeout(() => { const ta = this.composer.querySelector("textarea"); if (ta && window.innerWidth > 700) ta.focus(); }, 120);
  },

  hide() {
    this.openState = false;
    this.panel.classList.remove("in");
    this.panel.hidden = true;
    this.orb.classList.remove("hidden");
    this.orb.classList.toggle("working", !!S.busy);
    document.body.classList.remove("pilot-open");
    this.closePops();
  },

  /** Point the shared chat renderer (thread + scroll) at this panel. */
  attach() {
    thread = this.thread;
    chatScroller = this.body;
    composerBox = this.composer;
  },

  isWelcome() { return !!this.thread.querySelector(".pl-welcome"); },

  newChat() {
    if (S.busy) { toast("The agent is still working.", "info", 2000); return; }
    S.chatId = null;
    renderChatList();
    this.renderWelcome();
  },

  renderThread() {
    this.renderedChat = S.chatId;
    const chat = currentChat();
    if (!chat || !chat.turns.length) return this.renderWelcome();
    this.thread.replaceChildren(...chat.turns.map((t) => (t.role === "user" ? userMsg(t.text) : botMsg(t, false))));
    if (thread === this.thread) renderFollowups();
    this.autoFit();
    this.scroll(false);
  },

  scroll(smooth = true) { this.body.scrollTo({ top: this.body.scrollHeight, behavior: smooth ? "smooth" : "auto" }); },

  notify() {
    this.orb.classList.remove("working");
    if (!this.openState) this.orb.querySelector(".orb-badge").hidden = false;
    this.autoFit();
  },

  // ------------------------------------------------------------------ welcome screen
  async renderWelcome() {
    this.renderedChat = S.chatId;
    if (this.wide) { this.wide = false; this.applySize(); }
    const a = this.agent();
    const p = S.profile;
    const hr = new Date().getHours();
    const greet = hr < 12 ? "Good morning" : hr < 17 ? "Good afternoon" : "Good evening";
    const cartN = (S.cart && S.cart.item_count) || 0;
    const deal = ((S.store && S.store.rows.find((r) => r.id === "deals")) || { items: [] }).items.find((x) => x.image) || null;
    const can = (s) => (a.skills || []).includes(s);
    const tiles = [
      can("search") && { icon: "search", t: "Find a product", s: "budget, size, rating, delivery", go: () => this.prefill("I need ") },
      can("search") && { icon: "eye", t: "Shop while I watch", s: "live, step by step on the store", go: () => { Live.enable(true); this.prefill("Find me "); } },
      can("post_purchase") && { icon: "truck", t: "Track my orders", s: "live status and delays", go: () => ask("When will my orders arrive?") },
      can("post_purchase") && { icon: "return", t: "Returns & refunds", s: "damaged, wrong or unwanted", go: () => this.prefill("I'd like to return ") },
      can("checkout") && { icon: "card", t: cartN ? `Check out (${cartN})` : "Check out my cart", s: "you approve the payment", go: () => ask("Checkout my cart") },
      can("cart") && { icon: "tag", t: "Get me a better price", s: "coupon + negotiation", go: () => ask("Negotiate a better price for my cart") },
    ].filter(Boolean).slice(0, 4);
    const starters = (a.starters && a.starters.length && a.id !== "cartpilot") ? a.starters.map((s) => ({ icon: a.icon, label: s, prompt: s })) : (S.suggestions || []).slice(0, 4);
    const all = h("div", { class: "pl-all", hidden: true }, TOOLS.filter((t) => can(TOOL_SKILL[t.conn] || "search")).map((t) =>
      h("button", { onclick: () => useTool(t, this.composer.querySelector("textarea")) }, h("span", { class: "ic" }, t.icon), h("span", { class: "grow" }, h("b", {}, t.label), h("small", {}, t.hint)))));
    const hero = h("div", { class: "pl-hero" },
      h("div", { class: "pl-hero-top" }, a.id === "cartpilot" ? h("span", { class: "pl-hero-av orb" }) : h("span", { class: "pl-hero-av", style: `background:${a.color}` }, a.icon),
        h("div", {}, h("div", { class: "pl-hero-hi" }, `${greet}, ${first(p.name)}`),
          h("div", { class: "pl-hero-sub" }, a.id === "cartpilot" ? "I search, compare, negotiate and prepare checkout. You approve." : a.tagline))),
      h("div", { class: "pl-stats" },
        h("button", { onclick: () => openCart() }, ico("cart", 16), h("b", {}, cartN), h("span", {}, "in cart")),
        h("button", { onclick: () => { this.hide(); nav("#/orders"); } }, ico("truck", 16), h("b", { class: "pl-orders-n" }, "…"), h("span", {}, "on the way")),
        h("button", { onclick: () => { this.hide(); nav("#/offers"); } }, ico("tag", 16), h("b", {}, (S.store && S.store.offers || []).length), h("span", {}, "offers"))),
      deal && can("search") ? h("button", { class: "pl-deal", onclick: () => ask(`Tell me about ${deal.sku} and whether it's a good deal`) },
        h("span", { class: "pl-deal-img" }, pimage(deal)), h("span", { class: "grow" }, h("small", {}, "Deal picked for you"), h("b", {}, deal.name)),
        h("span", { class: "pl-deal-price" }, inr(deal.price))) : null);
    const w = h("div", { class: "pl-welcome" }, hero,
      h("div", { class: "pl-kicker" }, "What can I help with?"),
      h("div", { class: "pl-tiles" }, tiles.map((t) => h("button", { class: "pl-tile", onclick: t.go },
        h("span", { class: "pl-tile-ic" }, ico(t.icon, 18)), h("b", {}, t.t), h("small", {}, t.s)))),
      h("button", { class: "pl-seeall", onclick: () => { all.hidden = !all.hidden; this.scroll(); } }, "See everything I can do", ico("chevronRight", 16)),
      all,
      starters.length ? h("div", { class: "pl-kicker" }, a.id === "cartpilot" ? "Suggested for you" : `Try ${a.name}`) : null,
      h("div", { class: "pl-starters" }, starters.map((x) => h("button", { class: "chip fu", title: x.prompt, onclick: () => ask(x.prompt) }, `${x.icon} ${x.label}`))));
    this.thread.replaceChildren(w);
    this.body.scrollTop = 0;
    try {
      if (!this.orders) this.orders = await call("/api/orders");
      const moving = (this.orders.orders || []).filter((o) => ["shipped", "in_transit", "out_for_delivery", "delayed", "placed", "confirmed", "packed", "processing"].includes(o.status)).length;
      const el = w.querySelector(".pl-orders-n");
      if (el) el.textContent = moving;
    } catch (_) {}
  },

  /** Keep the chips in step with the page and the conversation (called whenever S.suggestions changes). */
  renderCtx() {
    if (!this.thread) return;
    const chips = (S.suggestions || []).slice(0, 4);
    const page = pageContext();
    const label = { compare: "For this comparison", product: "About this product", category: "For this aisle", search: "For this search", cart: "For your cart" }[page.kind] || "Suggested next";
    // Agentic nudge: when the assistant is closed, offer the one most useful action for the page you just opened.
    const key = JSON.stringify(page);
    if (!this.openState && !S.busy && chips[0] && key !== this._nudged && ["compare", "product", "category", "search"].includes(page.kind)
        && !sessionStorage.getItem("cp_tip_closed")) {
      this._nudged = key;
      this._tipPrompt = chips[0].prompt;
      this.tip.querySelector(".tip-text").textContent = `${chips[0].icon} ${chips[0].label}`;
      this.tip.hidden = false;
    }
    const mk = (x) => h("button", { class: "chip fu", title: x.prompt, onclick: () => ask(x.prompt) }, `${x.icon} ${x.label}`);
    const st = this.thread.querySelector(".pl-starters");
    if (st) { st.replaceChildren(...chips.map(mk)); return; }
    const fu = this.thread.querySelector(".followups");
    if (fu && chips.length) fu.replaceChildren(h("span", { class: "fu-label" }, label), ...chips.map(mk));
  },

  prefill(text) {
    this.show();
    const ta = this.composer.querySelector("textarea");
    if (!ta) return;
    ta.value = text;
    ta.focus();
    ta.setSelectionRange(text.length, text.length);
    ta.dispatchEvent(new Event("input"));
  },

  // ------------------------------------------------------------------ live runs
  liveCard(text) {
    const steps = h("ol", { class: "lv-steps" });
    const status = h("span", { class: "lv-status" }, "Understanding your request");
    const timer = h("span", { class: "lv-timer" }, "0.0s");
    const bar = h("div", { class: "lv-progress" }, h("i"));
    const card = h("div", { class: "lv-card running" },
      h("div", { class: "lv-head" }, h("span", { class: "lv-dot" }), h("b", {}, "Live on the store"), h("span", { class: "grow" }), timer),
      h("div", { class: "lv-now" }, h("span", { class: "spinner" }), status), bar, steps);
    const t0 = performance.now();
    const tick = setInterval(() => { if (!card.isConnected) return clearInterval(tick); timer.textContent = ((performance.now() - t0) / 1000).toFixed(1) + "s"; }, 100);
    let n = 0;
    return {
      el: card,
      step(icon, text, cls = "") {
        steps.querySelectorAll("li.cur").forEach((x) => x.classList.replace("cur", "done"));
        n += 1;
        const li = h("li", { class: "cur " + cls }, h("span", { class: "lv-i" }, icon), h("span", { class: "lv-t" }, text));
        steps.append(li);
        bar.firstChild.style.width = Math.min(92, 12 + n * 13) + "%";
        Pilot.scroll();
        return li;
      },
      status(t) { status.textContent = t; },
      done(ok = true, note) {
        clearInterval(tick);
        steps.querySelectorAll("li.cur").forEach((x) => x.classList.replace("cur", "done"));
        card.classList.remove("running");
        card.classList.add(ok ? "ok" : "stopped");
        bar.firstChild.style.width = "100%";
        status.textContent = note || (ok ? `Done in ${timer.textContent} · ${n} step${n === 1 ? "" : "s"}` : "Stopped");
        const sp = card.querySelector(".lv-now .spinner");
        if (sp) sp.replaceWith(ico(ok ? "check" : "stop", 16));
      },
    };
  },

  renderLiveBar() {
    const L = Live;
    const running = L.busy || L.running;
    this.controls.hidden = !running && !L.replaying;
    if (this.controls.hidden) return;
    const speedLabel = L.speed >= 9 ? "Instant" : L.speed >= 2 ? "Fast" : "Normal";
    this.controls.replaceChildren(...[
      h("button", { class: "lb" + (L.paused ? " on" : ""), title: L.paused ? "Resume" : "Pause", onclick: () => { L.setPaused(!L.paused); this.renderLiveBar(); } }, ico(L.paused ? "play" : "pause", 16), L.paused ? "Resume" : "Pause"),
      h("button", { class: "lb" + (L.stepMode ? " on" : ""), title: "Wait for me before each step", onclick: () => { L.stepMode = !L.stepMode; if (!L.stepMode) L.release(); this.renderLiveBar(); } }, ico("step", 16), "Step by step"),
      h("button", { class: "lb", title: "Animation speed", onclick: () => { L.speed = L.speed >= 9 ? 1 : L.speed >= 2 ? 10 : 2.2; local.set("live_speed", L.speed); this.renderLiveBar(); } }, ico("gauge", 16), speedLabel),
      L.nextResolve ? h("button", { class: "lb primary", onclick: () => { L.release(); this.renderLiveBar(); } }, ico("chevronRight", 16), "Next step") : null,
      h("span", { class: "grow" }),
      h("button", { class: "lb danger", title: "Stop and take over", onclick: () => L.stop() }, ico("stop", 14), "Stop")].filter(Boolean));
  },
};

const SKILL_LABEL = { search: "Find", cart: "Cart", checkout: "Checkout", post_purchase: "After-sales" };
const TOOL_SKILL = { catalog: "search", orders: "post_purchase", subscriptions: "post_purchase", negotiation: "cart", payments: "checkout", insights: "post_purchase" };
window.Pilot = Pilot;
