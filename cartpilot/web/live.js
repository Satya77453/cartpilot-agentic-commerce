/* CartPilot live mode and voice.

   Live mode: the shopper gives an instruction ("buy a smartwatch under ₹3,000") and watches the agent work
   on the real storefront: a cursor types into the search box, opens products, reads reviews, adds to the cart
   and opens checkout. Every visual step is driven by a real tool call streamed from the server (the `ui` hint
   on each trace event), so what you see is what the agent did. The shopper can pause, go step by step,
   speed up, stop, or type/speak a new instruction at any time. Payment still needs the Trusted Surface.

   Voice: speech-to-text with the browser's Web Speech API (Chrome / Edge; English-India or Hindi) and
   optional spoken replies (speechSynthesis). */
"use strict";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ================================================================== voice
const Voice = {
  SR: window.SpeechRecognition || window.webkitSpeechRecognition || null,
  lang: "en-IN",
  rec: null,
  get replies() { try { return !!JSON.parse(localStorage.getItem("cp2_voice_replies") || "false"); } catch (_) { return false; } },
  set replies(v) { localStorage.setItem("cp2_voice_replies", JSON.stringify(!!v)); },

  micButton(ta, submit) {
    const btn = h("button", { type: "button", class: "mic", title: this.SR ? "Speak (Alt+M)" : "Voice input needs Chrome or Edge", "aria-label": "Voice input" }, ico("mic", 18));
    btn.addEventListener("click", () => (this.rec ? this.stop() : this.start(ta, submit, btn)));
    ta._mic = btn;
    return btn;
  },

  // Keeps listening while you pause to think: sends only after ~2.5 s of silence (or when you tap the mic).
  // Chrome ends a recognition session on its own after short pauses, so we quietly restart it and keep the text.
  start(ta, submit, btn) {
    if (!this.SR) { toast("Voice input works in Chrome and Edge. Please type your request here.", "info", 4000); return; }
    if (window.speechSynthesis) speechSynthesis.cancel();
    const SILENCE = Number(local.get("mic_silence_ms", 2500)) || 2500;
    const placeholder = ta.placeholder;
    let committed = ta.value.trim() ? ta.value.trim() + " " : "";   // text from finished sessions
    let heard = false, done = false, timer = 0, rec = null;
    const finish = () => { if (done) return; done = true; clearTimeout(timer); try { rec && rec.stop(); } catch (_) {} };
    const arm = () => { clearTimeout(timer); timer = setTimeout(finish, SILENCE); };
    const open = () => {
      rec = new this.SR();
      rec.lang = this.lang;
      rec.interimResults = true;
      rec.continuous = true;
      let session = "";
      rec.onresult = (e) => {
        let text = "";
        for (const r of e.results) text += r[0].transcript;
        session = text;
        heard = heard || !!text.trim();
        ta.value = (committed + text).replace(/\s+/g, " ").trimStart();
        ta.dispatchEvent(new Event("input"));
        arm();
      };
      rec.onerror = (e) => {
        if (e.error === "no-speech" && !done) return;           // a pause, not an error: keep listening
        const msg = { "not-allowed": "Microphone access is blocked. Allow it for this site in the browser's address bar.",
          "service-not-allowed": "Microphone access is blocked. Allow it for this site in the browser's address bar.",
          network: "Voice input needs internet access (the browser's speech service).", "audio-capture": "No microphone was found." }[e.error];
        if (msg) { toast(msg, "bad", 4000); done = true; }
      };
      rec.onend = () => {
        committed = (committed + session + " ").replace(/\s+/g, " ");
        if (!done) { try { open(); return; } catch (_) { done = true; } }   // browser stopped early: resume
        this.rec = null;
        btn.classList.remove("on");
        ta.placeholder = placeholder;
        if (heard && ta.value.trim()) submit();
      };
      rec.start();
      this.rec = { stop: finish };
    };
    try { open(); } catch (_) { return; }
    arm();
    clearTimeout(timer); timer = setTimeout(finish, 8000);          // nothing said at all for 8 s: give up
    btn.classList.add("on");
    ta.placeholder = this.lang === "hi-IN" ? "बोलिए… रुकने पर भेज दूँगा" : "Listening… take your time. I send after a short pause (tap mic to send now)";
  },

  stop() { if (this.rec) try { this.rec.stop(); } catch (_) {} },

  speak(text, force) {
    if (!window.speechSynthesis || (!force && !this.replies) || !text) return;
    const clean = String(text).replace(/\*\*/g, "").replace(/^\s*[-•]\s+/gm, "").replace(/[✅✓✋🛡️🔐📦⭐🛒💳🤝🔎👀⏰]/gu, "").slice(0, 700);
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(clean);
    u.lang = this.lang;
    const v = speechSynthesis.getVoices().find((x) => x.lang === this.lang) || speechSynthesis.getVoices().find((x) => x.lang.startsWith(this.lang.slice(0, 2)));
    if (v) u.voice = v;
    u.rate = 1.02;
    speechSynthesis.speak(u);
  },

  replyToggle() {
    const b = h("button", { class: "badge " + (this.replies ? "ai" : "muted"), title: "Read the agent's replies aloud" }, this.replies ? "🔊 Voice replies on" : "🔇 Voice replies off");
    b.addEventListener("click", () => {
      this.replies = !this.replies;
      b.className = "badge " + (this.replies ? "ai" : "muted");
      b.textContent = this.replies ? "🔊 Voice replies on" : "🔇 Voice replies off";
      if (!this.replies && window.speechSynthesis) speechSynthesis.cancel();
    });
    return b;
  },

  langToggle() {
    const b = h("button", { class: "lt-btn", title: "Voice language" }, this.lang === "hi-IN" ? "हिं" : "EN");
    b.addEventListener("click", () => {
      this.lang = this.lang === "hi-IN" ? "en-IN" : "hi-IN";
      b.textContent = this.lang === "hi-IN" ? "हिं" : "EN";
      toast(this.lang === "hi-IN" ? "Voice: Hindi (हिन्दी)" : "Voice: English (India)", "info", 1800);
    });
    return b;
  },
};

document.addEventListener("keydown", (e) => {
  if (e.altKey && (e.key === "m" || e.key === "M")) {
    const ta = document.activeElement && document.activeElement.tagName === "TEXTAREA" ? document.activeElement
      : document.querySelector(".pilot:not([hidden]) textarea") || document.querySelector(".composer textarea");
    if (ta && ta._mic) { e.preventDefault(); ta._mic.click(); }
  }
});

// ================================================================== live mode
// The live run is shown in the assistant panel (pilot.js): a step timeline, a running clock and controls
// (pause, step by step, speed, stop). The store itself is driven by the `ui` hints the server streams.
const Live = {
  queue: [], running: false, paused: false, stepMode: false, speed: 2.2, busy: false, stopped: false,
  pending: [], abort: null, nextResolve: null, drainResolvers: [], card: null, replaying: false, didSearch: false,

  syncToggle() {
    const t = $("live-toggle");
    if (t) { t.classList.toggle("on", !!S.liveMode); t.setAttribute("aria-pressed", String(!!S.liveMode)); }
    document.body.classList.toggle("live-on", !!S.liveMode);
    if (window.Pilot) Pilot.renderHead();
  },

  enable(on) {
    const was = !!S.liveMode;
    S.liveMode = !!on;
    local.set("live", S.liveMode);
    this.speed = Number(local.get("live_speed", 2.2)) || 2.2;
    this.syncToggle();
    if (on) {
      if ((location.hash || "").startsWith("#/chat")) nav("#/home");
      Pilot.show();
      if (!was) {
        Pilot.thread.append(h("div", { class: "pl-switch live" }, ico("eye", 16),
          "Live mode is on. Tell me what to buy and watch me do it on the store, step by step. You approve the payment."));
        Pilot.scroll();
      }
    } else {
      this.stop(true);
      $("ghost").hidden = true;
      if (was && Pilot.openState) { Pilot.thread.append(h("div", { class: "pl-switch" }, ico("chat", 16), "Back to chat mode.")); Pilot.scroll(); }
    }
  },

  // legacy entry points (older markup) - the dock now lives inside the assistant panel
  openDock() { Pilot.show(); },
  closeDock() {},
  renderStarters() {},

  narrate(icon, text, cls = "") { return this.card ? this.card.step(icon, text, cls) : null; },
  setStatus(t) { if (this.card) this.card.status(t); Pilot.renderLiveBar(); },
  setPaused(p) { this.paused = p; this.setStatus(p ? "Paused - press Resume" : "Working…"); },

  // ---------------------------------------------------------------- instructions
  // ---------------------------------------------------------------- plan first, then act
  // The agent proposes its steps; nothing on the store changes until the shopper approves.
  planFirst() { return local.get("live_plan_first", true) !== false; },
  async propose(text) {
    Pilot.show(); Pilot.attach();
    if (!S.chatId) { newChatRecord(text); thread.replaceChildren(); }
    Pilot.renderedChat = S.chatId;
    document.querySelectorAll(".followups").forEach((el) => el.remove());
    thread.append(userMsg(text));
    const box = h("div", { class: "plan-card" }, h("div", { class: "plan-head" }, h("span", { class: "spinner" }), "Planning…"));
    thread.append(h("div", { class: "msg bot" }, botAv(), h("div", { class: "content" }, box)));
    Pilot.scroll();
    let plan;
    try { plan = await call("/api/live/plan", { method: "POST", body: { message: text, session_id: S.chatId } }); }
    catch (e) { box.replaceChildren(h("div", { class: "err" }, e.message)); return; }
    const go = h("button", { class: "btn ai sm" }, ico("play", 14), plan.writes ? "Approve & run" : "Run it");
    const edit = h("button", { class: "btn sm ghost" }, ico("edit", 14), "Edit");
    const cancel = h("button", { class: "btn sm ghost" }, "Cancel");
    const auto = h("label", { class: "plan-auto" }, (() => { const c = h("input", { type: "checkbox" });
      c.onchange = () => { local.set("live_plan_first", !c.checked); toast(c.checked ? "Live mode will act straight away. Payments still need you." : "I'll show my plan first.", "info", 2500); }; return c; })(),
      " Skip plans next time");
    box.replaceChildren(
      h("div", { class: "plan-head" }, ico("spark", 16), h("b", {}, "Here's my plan"), h("span", { class: "plan-meta" }, plan.summary)),
      h("ol", { class: "plan-steps" }, plan.steps.map((st, i) => h("li", { class: "ps-" + st.kind, "data-i": i },
        h("span", { class: "ps-ic" }, st.icon), h("span", { class: "grow" }, st.text),
        st.kind === "write" ? h("span", { class: "ps-tag" }, "changes cart") : st.kind === "gate" ? h("span", { class: "ps-tag gate" }, "your approval") : null))),
      h("div", { class: "plan-safety" }, ico("shield", 13), plan.safety.join(" · ")),
      h("div", { class: "plan-actions" }, go, edit, cancel, h("span", { class: "grow" }), auto));
    Pilot.scroll();
    const close = (label) => { box.classList.add("decided"); box.querySelector(".plan-actions").replaceChildren(h("span", { class: "plan-done" }, label)); this.pendingPlan = null; };
    this.pendingPlan = { text, approve: () => { close("✓ Approved. Watch the store"); this.run(text, { echo: false }); }, cancel: () => close("Cancelled. Nothing was changed") };
    go.onclick = () => this.pendingPlan && this.pendingPlan.approve();
    cancel.onclick = () => this.pendingPlan && this.pendingPlan.cancel();
    edit.onclick = () => { this.pendingPlan && this.pendingPlan.cancel(); Pilot.prefill(text); };
    this.speak && this.speak(`Here's my plan: ${plan.steps.length} steps. Say approve to start.`);
  },

  instruct(text) {
    if (!S.liveMode) this.enable(true);
    if (this.pendingPlan) {
      if (/^\s*(yes|yep|ok(ay)?|approve[d]?|go( ahead)?|do it|run( it)?|start|proceed|sure)\b/i.test(text)) { thread.append(userMsg(text)); return this.pendingPlan.approve(); }
      if (/^\s*(no|cancel|stop|don'?t)\b/i.test(text)) { thread.append(userMsg(text)); return this.pendingPlan.cancel(); }
      this.pendingPlan.cancel();
    }
    if (!this.busy && !this.running && this.planFirst()) return this.propose(text);
    if (this.busy || this.running) {
      this.pending.push(text);
      this.narrate("📝", `Noted: “${text}”. I'll do that next.`, "note");
      return;
    }
    this.run(text);
  },

  async run(text, opts = {}) {
    this.busy = true;
    S.busy = true;
    this.stopped = false;
    this.didSearch = false;
    this.paused = false;
    this.speed = Number(local.get("live_speed", 2.2)) || 2.2;
    Pilot.show();
    Pilot.attach();
    closeOverlays();
    closeModal();
    if (!S.chatId) newChatRecord(text);
    Pilot.renderedChat = S.chatId;
    const chat = currentChat();
    if (!chat.turns.length && opts.echo !== false) thread.replaceChildren();
    chat.turns.push({ role: "user", text });
    chat.updated = Date.now();
    saveChats();
    renderChatList();
    document.querySelectorAll(".followups").forEach((el) => el.remove());
    if (opts.echo !== false) thread.append(userMsg(text));
    this.card = Pilot.liveCard(text);
    thread.append(this.card.el);
    Pilot.scroll();
    Pilot.renderLiveBar();
    this.ghostHome();
    const ctrl = new AbortController();
    this.abort = ctrl;
    const events = [];
    let result = null, error = null;
    const t0 = performance.now();
    const context = shoppingContext();
    S.focus = null;
    this.narrate("🧠", "Reading your request and planning the steps");
    try {
      await apiStream("/api/chat", { message: text, session_id: chat.id, stream: true, disabled_connectors: [...S.disabled], context, agent_id: S.agentId }, (ev, data) => {
        if (ev === "trace") {
          const e = data.event || data;
          events.push(e);
          if (e.kind === "handoff" && /handed this to/.test(e.title || "")) this.narrate("🤝", e.title + (e.detail ? ` - ${e.detail}` : ""), "note");
          else if (e.kind === "handoff") this.setStatus(`${e.agent_label} is working`);
          else if (e.kind === "llm") this.setStatus(`${e.agent_label} is thinking`);
          if (e.kind === "guardrail") this.narrate("🛡️", e.title, "guard");
          if (e.kind === "plan" && e.detail && typeof e.detail.kept === "number") {
            const ic = /^Sorted/.test(e.title) ? "↕️" : /^Removed/.test(e.title) ? "🧹" : /^Kept/.test(e.title) ? "🎯" : /^Ranked/.test(e.title) ? "⚖️" : /^Shortlisted/.test(e.title) ? "⭐" : "🔎";
            this.narrate(ic, e.title + (/^(Removed|Kept)/.test(e.title) ? ` · ${e.detail.kept} left` : ""), "note");
          }
          if (e.ui) this.enqueue(e.ui);
        } else if (ev === "result") result = data;
        else if (ev === "error") error = data.error;
      }, ctrl.signal);
      if (error) throw new Error(error);
      this.setStatus("Finishing on the store");
      await this.drained();
      if (this.stopped) return;
      if (!result) throw new Error("No answer came back from the agents. Please try again.");
      const turn = { role: "assistant", text: result.text, blocks: result.blocks, mode: result.mode, usage: result.usage, live: true,
        fallbacks: result.fallbacks || [], trace: compactTrace(result.trace || events), secs: (performance.now() - t0) / 1000,
        suggestions: result.suggestions || [], handoff: result.handoff || null };
      if (result.handoff) Pilot.adopt(result.handoff.to);
      chat.turns.push(turn);
      chat.updated = Date.now();
      saveChats();
      await this.finish(turn, result);
    } catch (e) {
      if (e.name === "AbortError" || this.stopped) return;
      if (e.status === 401) { signOut(); return; }
      this.narrate("⚠️", e.message, "bad");
      if (this.card) this.card.done(false, "Something went wrong");
    } finally {
      this.busy = false;
      S.busy = false;
      this.abort = null;
      if (!this.stopped) this.ghostAway();
      Pilot.renderLiveBar();
      Pilot.notify();
      refreshSuggestions();
      refreshMetrics();
      refreshNotifications();
      renderChatList();
      if (this.pending.length && !this.stopped) setTimeout(() => this.run(this.pending.shift()), 300);
    }
  },

  async finish(turn, result) {
    const blocks = turn.blocks || [];
    if (result && result.cart) setCart(result.cart);
    const prods = blocks.find((b) => b.type === "products");
    if (prods && !this.didSearch && (prods.items || []).length) {
      this.showResults({ query: "", constraints: prods.constraints, products: prods.items, total: prods.items.length });
    }
    if (prods?.items?.length && !blocks.some(b=>["approval","cart","comparison","compare"].includes(b.type))) {
      this.latest = {block:prods,persona:S.persona};
      if(window.innerWidth<=960) Pilot.hide();
      $("main").replaceChildren(decisionBoard(prods));
      $("main").scrollTop=0;
      window.scrollTo(0,0);
    }
    const gap = blocks.find(b=>b.type==="budget_gap");
    if(gap){
      this.latest={block:gap,persona:S.persona};
      this.narrate("✓",gap.floor?"Lowest eligible price is "+inr(gap.floor-gap.cap)+" above your cap. Cart unchanged.":"No match even after checking other prices.");
      if(window.innerWidth<=960) Pilot.hide();
      $("main").replaceChildren(budgetBoard(gap));
      $("main").scrollTop=0;
      window.scrollTo(0,0);
    }
    const decision=blocks.find(b=>b.type==="choice");
    if(decision){
      this.narrate("✓",decision.winner.sku+" wins for "+decision.criterion);
      $("search-input").value="";
      const v=document.querySelector("#main .cmp-verdict");
      if(v){
        v.querySelector(".choice-panel")?.remove();
        v.prepend(choicePanel(decision,true));
        document.querySelector("#main .cmp-table")?.dispatchEvent(new CustomEvent("agent-choice",{detail:decision.winner.sku}));
        for(const el of v.querySelectorAll(".cv-head,.cv-summary,.cv-picks")) el.style.display="none";
      }
    }
    const near = blocks.find((b) => b.type === "near_misses");
    if (near && (near.items || []).length && !(prods && (prods.items || []).length)) {
      this.narrate("🧭", "No exact match, so I'm showing the closest options and what each one misses");
      $("main").replaceChildren(h("div", { class: "page" },
        h("div", { class: "agent-results-head" }, h("span", { class: "mini-orb" }),
          h("div", { class: "grow" }, h("b", {}, "Closest options"), h("div", { class: "small muted" }, "Nothing met every requirement. Each card says what it misses, so you can decide what can bend."))),
        h("div", { class: "grid" }, near.items.map((p) => productCard(p, { misses: true })))));
    }
    if (blocks.some((b) => b.type === "order" || b.type === "orders" || b.type === "return" || b.type === "ticket") && !(location.hash || "").startsWith("#/orders")) {
      nav("#/orders");
    }
    const appr = blocks.find((b) => b.type === "approval");
    if (appr) this.narrate("✋", "Your turn: review and approve. I can't pay for you.", "you-turn");
    this.card.done(true);
    thread.append(botMsg(turn, true));
    renderFollowups();
    Pilot.scroll();
    Voice.speak(turn.text);
    if (appr) {
      await sleep(400);
      appr.kind === "subscription" ? openSubscriptionApproval(appr) : openApproval(appr);
    }
  },

  stop(silent) {
    const was = this.busy || this.running;
    this.stopped = true;
    this.queue = [];
    if (this.abort) try { this.abort.abort(); } catch (_) {}
    this.paused = false;
    this.release();
    this.drainResolvers.splice(0).forEach((r) => r());
    this.busy = false;
    S.busy = false;
    this.replaying = false;
    $("ghost").hidden = true;
    if (!silent && was) {
      this.narrate("⏹", "Stopped. You're in control. Anything already done (like items added to your cart) stays as it is.", "note");
      if (this.card) this.card.done(false, "Stopped by you");
      refreshCart();
    }
    if (window.Pilot) Pilot.renderLiveBar();
  },

  // ---------------------------------------------------------------- replay a finished chat turn
  async replay(turn) {
    if (this.busy || this.running) { toast("The agent is busy, try again in a moment.", "info", 2000); return; }
    const actions = (turn.trace || []).map((e) => e.ui).filter(Boolean);
    if (!actions.length) return;
    Pilot.show();
    Pilot.attach();
    this.replaying = true;
    this.stopped = false;
    this.didSearch = false;
    this.card = Pilot.liveCard("replay");
    thread.append(this.card.el);
    this.narrate("▶", "Replaying what the agent did, on the store", "you");
    Pilot.renderLiveBar();
    this.ghostHome();
    for (const a of actions) this.enqueue(Object.assign({ replay: true }, a));
    await this.drained();
    if (this.stopped) return;
    this.card.done(true, "Replay finished");
    this.replaying = false;
    Pilot.renderLiveBar();
    this.ghostAway();
  },

  // ---------------------------------------------------------------- action queue
  enqueue(a) {
    this.queue.push(a);
    if (!this.running) this.pump();
  },

  drained() {
    if (!this.running && !this.queue.length) return Promise.resolve();
    return new Promise((r) => this.drainResolvers.push(r));
  },

  release() { if (this.nextResolve) { const r = this.nextResolve; this.nextResolve = null; r(); } },

  async pump() {
    this.running = true;
    Pilot.renderLiveBar();
    while (this.queue.length && !this.stopped) {
      while (this.paused && !this.stopped) await sleep(120);
      const a = this.queue.shift();
      try { await this.perform(a); } catch (e) { console.warn("live step failed", a, e); }
      if (this.stepMode && this.queue.length && !this.stopped) {
        this.setStatus("Waiting for you: press Next step");
        await new Promise((r) => { this.nextResolve = r; Pilot.renderLiveBar(); });
        this.setStatus("Working…");
      }
    }
    this.running = false;
    Pilot.renderLiveBar();
    this.drainResolvers.splice(0).forEach((r) => r());
  },

  get instant() { return this.speed >= 9; },
  dur(ms) { return Math.round(ms / this.speed); },

  // ---------------------------------------------------------------- ghost cursor
  ghostHome() {
    const g = $("ghost");
    if (this.instant) { g.hidden = true; return; }
    g.hidden = false;
    const d = (Pilot.panel && !Pilot.panel.hidden ? Pilot.panel : document.body).getBoundingClientRect();
    this.ghostAt(Math.max(20, d.left - 30), Math.min(window.innerHeight - 60, d.top + 60), 0);
  },
  ghostAway() { setTimeout(() => { if (!this.busy && !this.running) $("ghost").hidden = true; }, 1200); },
  ghostAt(x, y, ms) {
    const g = $("ghost");
    g.style.transitionDuration = `${ms}ms`;
    g.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    g._x = x; g._y = y;
  },
  async moveTo(el) {
    if (!el || this.stopped) return;
    const r0 = el.getBoundingClientRect();
    if (r0.top < 70 || r0.bottom > window.innerHeight - 20) { el.scrollIntoView({ behavior: this.instant ? "auto" : "smooth", block: "center" }); await sleep(this.dur(380)); }
    if (this.instant) return;
    const g = $("ghost");
    g.hidden = false;
    const r = el.getBoundingClientRect();
    const x = r.left + Math.min(r.width * 0.5, 60), y = r.top + r.height * 0.55;
    const dist = Math.hypot(x - (g._x || 0), y - (g._y || 0));
    const ms = this.dur(Math.max(260, Math.min(650, dist * 0.6)));
    this.ghostAt(x, y, ms);
    await sleep(ms + 40);
  },
  async click(el) {
    if (!el || this.stopped) return;
    el.classList.add("agent-press");
    setTimeout(() => el.classList.remove("agent-press"), 240);
    if (this.instant) return;
    const g = $("ghost");
    const ring = h("span", { class: "ripple" });
    ring.style.left = `${g._x}px`; ring.style.top = `${g._y}px`;
    document.body.append(ring);
    setTimeout(() => ring.remove(), 600);
    await sleep(this.dur(220));
  },
  focus(el, ms = 1400) {
    if (!el) return;
    el.classList.add("agent-focus");
    setTimeout(() => el.classList.remove("agent-focus"), ms);
  },
  pick(card, k) {
    card.classList.add("agent-pick");
    if (!card.querySelector(".pick-tag")) card.append(h("span", { class: "pick-tag" }, k === 0 ? "★ Agent's top pick" : `Agent's pick #${k + 1}`));
  },
  async typeInto(input, text) {
    input.focus();
    if (this.instant) { input.value = String(text); return; }
    input.value = "";
    for (const ch of String(text)) {
      if (this.stopped) return;
      input.value += ch;
      await sleep(this.dur(22 + Math.random() * 22));
    }
  },
  async waitFor(sel, ms = 3500) {
    const t = Date.now();
    while (Date.now() - t < ms) { const el = document.querySelector(sel); if (el) return el; await sleep(60); }
    return null;
  },
  name(sku) { return (S.subInfo[sku] || {}).name || sku; },

  // ---------------------------------------------------------------- what each tool looks like on the store
  async perform(a) {
    if (a.sku && a.name) S.subInfo[a.sku] = Object.assign(S.subInfo[a.sku] || {}, { name: S.subInfo[a.sku] && S.subInfo[a.sku].name || a.name });
    switch (a.action) {
      case "search": return this.doSearch(a);
      case "present": return this.doPresent(a);
      case "view_product": return this.doView(a);
      case "stock_check": return this.narrate("✓",a.available?"Stock confirmed for the selected item":"Stock could not be confirmed");
      case "compare": return this.doCompare(a);
      case "cart_update": return this.doCart(a);
      case "open_cart": return this.doOpenCart(a);
      case "checkout": return this.doCheckout(a);
      case "orders": return this.doOrders(a);
      case "subscriptions": return this.doSubs(a);
      default: return null;
    }
  },

  queryText(a) {
    const c = a.constraints || {};
    if (a.group) return a.group + "s";
    if(c.subcategory){
      const features = Object.entries(c.required||{}).filter(([,v])=>v).map(([k,v])=>v===true?k.replaceAll("_"," "):v);
      return [SUB_LABEL[c.subcategory]||c.subcategory,...features,c.max_price?"under "+inr(c.max_price):""].filter(Boolean).join(" ");
    }
    if(a.query) return a.query;
    return [SUB_LABEL[c.subcategory] || c.subcategory || "", c.max_price ? `under ₹${c.max_price}` : ""].join(" ").trim() || "products";
  },

  async doSearch(a) {
    this.didSearch = true;
    this.latest = null;
    const q = this.queryText(a);
    this.narrate("🔎", `Searching the store for “${q}”`);
    closeOverlays();
    if ((location.hash || "").startsWith("#/chat")) { nav("#/home"); await sleep(150); }
    const input = $("search-input");
    await this.moveTo(input);
    await this.click(input);
    await this.typeInto(input, q);
    await this.moveTo(document.querySelector("#search-form .go"));
    await this.click(document.querySelector("#search-form .go"));
    this.showResults(a);
    await sleep(this.dur(350));
    const n = (a.products || []).length;
    const tot = a.total || n;
    if (a.browse) {
      this.narrate("👀", `Broad request: ${tot.toLocaleString("en-IN")} ${a.group ? a.group + "s" : "products"} in ${a.kinds || n} kinds. Looking around first, not picking a winner`, "note");
      this.narrate("🧺", `Showing one of each kind (best-rated of its kind). I'll ask what you need`, "note");
      const cards = [...document.querySelectorAll("#main .pcard")].slice(0, 6);
      for (const c of cards) { if (this.stopped) return; this.focus(c, 500); await sleep(this.dur(120)); }
      return;
    }
    this.narrate(n ? "✅" : "🤔", n ? `${tot} product${tot === 1 ? " meets" : "s meet"} every requirement. Checking the best ${tot === 1 ? "one" : "ones"}…`
      : "No exact match. Checking which constraint blocked the search.");
    const cards = [...document.querySelectorAll("#main .pcard")].slice(0, 3);
    for (const c of cards) { if (this.stopped) return; this.focus(c, 600); await sleep(this.dur(160)); }
  },

  showResults(a) {
    const products = a.products || [];
    for (const p of products) remember(p);
    const c = a.constraints || {};
    const chips = [];
    if (c.subcategory) chips.push(SUB_LABEL[c.subcategory] || c.subcategory);
    for (const [k, v] of Object.entries(c.required || {})) chips.push(v === true ? k.replace(/_/g, " ") : `${k.replace(/_/g, " ")}: ${v}`);
    for (const [k, v] of Object.entries(c.min || {})) chips.push(`${k.replace(/_/g, " ")} ≥ ${v}`);
    if (c.max_price) chips.push(`≤ ${inr(c.max_price)}`);
    if (c.rating_min) chips.push(`${c.rating_min}★+`);
    for (const x of c.brands_exclude || []) chips.push("not " + x);
    for (const x of c.brands_include || []) chips.push(x);
    if (c.deliver_within_days) chips.push(`delivery ≤ ${c.deliver_within_days} days`);
    const hash = "#/search?agent=1";
    if (location.hash !== hash) history.pushState(null, "", hash);
    S.lastRoute = hash;
    $("main").replaceChildren(h("div", { class: "page" },
      h("div", { class: "agent-results-head" }, h("span", { class: "mini-orb" }),
        h("div", { class: "grow" }, h("b", {}, a.query ? `Results for “${a.query}”` : "Your agent's results"),
          h("div", { class: "small muted" }, "Checking price, stock and delivery against your request…")),
        chips.length ? h("div", { class: "understood" }, h("span", {}, "Understood:"), chips.map((x) => h("span", { class: "tagchip" }, x))) : null),
      products.length ? h("div", { class: "grid live-grid" }, products.map((p) => productCard(p,{comparable:true})))
        : h("div", { class: "empty" }, h("div", { class: "big" }, "🔍"), h("p", {}, "No product meets every requirement. Checking the limiting constraint…"))));
    window.scrollTo(0, 0);
  },

  async doPresent(a) {
    const skus = a.skus || [];
    if (!skus.length) return;
    this.narrate("⭐", skus.length === 1 ? `Shortlisted ${this.name(skus[0])}` : `Shortlisted ${skus.length} products for you`);
    for (const [k, sku] of skus.entries()) {
      const card = document.querySelector(`#main .pcard[data-sku="${sku}"]`);
      if (!card) continue;
      await this.moveTo(card.querySelector(".ptitle") || card);
      this.pick(card, k);
      this.focus(card, 900);
      await sleep(this.dur(300));
    }
  },

  async doView(a) {
    const sku = a.sku;
    if (!sku) return;
    const drawerOpen = !$("product-drawer").hidden && document.querySelector(`#product-drawer .qty-slot[data-sku="${sku}"]`);
    if (!drawerOpen) {
      this.narrate("👀", `Opening ${this.name(sku)}`);
      const card = document.querySelector(`#main .pcard[data-sku="${sku}"]`);
      if (card) { await this.moveTo(card.querySelector(".pimg")); await this.click(card.querySelector(".pimg")); }
      openProduct(sku, { section: a.section, live: true });
      await this.waitFor(`#product-drawer .qty-slot[data-sku="${sku}"]`);
      await sleep(this.dur(500));
    }
    if (a.section === "reviews") {
      this.narrate("⭐", `Reading customer reviews of ${this.name(sku)}`);
      const box = await this.waitFor("#pd-reviews .rv-grid", 4000);
      if (box) { box.scrollIntoView({ behavior: "smooth", block: "start" }); await sleep(this.dur(500)); await this.moveTo(box); this.focus($("pd-reviews"), 1800); }
      await sleep(this.dur(700));
    } else {
      const price = document.querySelector("#product-drawer .price-row");
      if (price) { await this.moveTo(price); this.focus(price, 900); }
      const spec = document.querySelector("#product-drawer .attr-table, #product-drawer .pd-bullets");
      if (spec) { this.narrate("📋", "Checking price, delivery and specifications"); spec.scrollIntoView({ behavior: "smooth", block: "center" }); await sleep(this.dur(500)); await this.moveTo(spec); this.focus(spec, 1000); await sleep(this.dur(400)); }
    }
  },

  async doCompare(a) {
    const skus = a.skus || [];
    if (skus.length < 2) return;
    this.narrate("⚖️", `Comparing ${skus.map((s) => this.name(s)).join(" vs ")}`);
    closeOverlays();
    try {
      S.compare = await Promise.all(skus.map((s) => call(`/api/products/${s}`)));
      renderCompareTray();
      nav("#/compare");
      const v = await this.waitFor("#main .cmp-verdict", 5000);
      if (v) { await this.moveTo(v); this.focus(v, 1400); }
      await sleep(this.dur(900));
    } catch (_) {}
  },

  async doCart(a) {
    const sku = a.sku;
    if (a.already) {     // buying something that is already in the cart: point at it, don't add it again
      this.narrate("✅", `${this.name(sku)} is already in your cart (×${a.qty}), so I'm not adding it again`, "note");
      const badge = $("cart-btn");
      if (badge) { await this.moveTo(badge); this.focus(badge, 900); }
      await sleep(this.dur(500));
      return;
    }
    const verb = a.tool === "remove_from_cart" ? "Removing" : a.tool === "update_cart_item" ? "Updating" : a.tool === "reorder_items" ? "Re-adding" : "Adding";
    this.narrate("🛒", sku ? `${verb} ${this.name(sku)}${a.qty > 1 ? " ×" + a.qty : ""} ${verb === "Removing" ? "from" : "to"} your cart` : "Updating your cart");
    let btn = sku && (document.querySelector(`#product-drawer:not([hidden]) .qty-slot[data-sku="${sku}"] button`)
      || document.querySelector(`#main .pcard[data-sku="${sku}"] .qty-slot button`));
    if (!btn && sku && a.tool === "add_to_cart") {
      openProduct(sku);
      await this.waitFor(`#product-drawer .qty-slot[data-sku="${sku}"]`);
      await sleep(this.dur(400));
      btn = document.querySelector(`#product-drawer .qty-slot[data-sku="${sku}"] button`);
    }
    if (btn) { await this.moveTo(btn); await this.click(btn); }
    await refreshCart();
    flyToCart(btn || $("cart-btn"), a.tool === "remove_from_cart" ? "−1" : "+" + (a.qty || 1));
    await sleep(this.dur(500));
  },

  async doOpenCart(a) {
    const text = { negotiate_price: ["🤝", "Negotiating a better price with the merchant's agent"], apply_best_coupon: ["🏷️", "Finding and applying the best coupon"] }[a.tool] || ["🛒", "Opening your cart"];
    this.narrate(text[0], text[1]);
    if ($("cart-drawer").hidden) { await this.moveTo($("cart-btn")); await this.click($("cart-btn")); }
    await refreshCart();
    openCart();
    await sleep(this.dur(900));
    const nego = document.querySelector("#cart-drawer .nego, #cart-drawer .price-box");
    if (nego) { await this.moveTo(nego); this.focus(nego, 1400); await sleep(this.dur(600)); }
  },

  async doCheckout(a) {
    this.narrate("💳", "Preparing a merchant-signed checkout");
    const buyInDrawer = document.querySelector("#product-drawer:not([hidden]) .pd-buy .btn.buy");
    if (buyInDrawer) { await this.moveTo(buyInDrawer); await this.click(buyInDrawer); }
    else {
      if ($("cart-drawer").hidden) { await this.moveTo($("cart-btn")); await this.click($("cart-btn")); await refreshCart(); openCart(); await sleep(this.dur(500)); }
      const go = document.querySelector("#cart-drawer .drawer-foot .btn.buy");
      if (go) { await this.moveTo(go); await this.click(go); }
    }
    this.narrate("🛡️", `Guardian checked your spending rules${a.total ? ` for ${inr(a.total)}` : ""}`, "guard");
    await sleep(this.dur(500));
    closeOverlays();
  },

  async doOrders(a) {
    const what = { track_order: ["📦", `Checking the courier's tracking for ${a.order_id || "your order"}`], get_order: ["📦", `Opening order ${a.order_id || ""}`],
      cancel_order: ["✖️", `Cancelling order ${a.order_id || ""}`], request_return: ["↩️", `Starting a return for ${a.order_id || "your order"}`],
      create_support_ticket: ["🎫", `Raising a support ticket for ${a.order_id || "your order"}`], list_orders: ["📦", "Looking through your orders"] }[a.tool] || ["📦", "Opening your orders"];
    this.narrate(what[0], what[1]);
    closeOverlays();
    if (!(location.hash || "").startsWith("#/orders") || a.replay) {
      const link = document.querySelector(".nav-orders");
      if (link) { await this.moveTo(link); await this.click(link); }
      S.lastRoute = null;
      nav("#/orders");
      await this.waitFor("#main .order-card", 4000);
    }
    if (!a.order_id) return;
    const card = document.querySelector(`#main .order-card[data-order="${a.order_id}"]`);
    if (!card) return;
    await this.moveTo(card.querySelector(".oid") || card);
    this.focus(card, 2200);
    const label = { cancel_order: /cancel/i, request_return: /return/i, track_order: /track/i, create_support_ticket: /damaged|report/i }[a.tool];
    const btn = label && [...card.querySelectorAll(".order-actions .btn")].find((b) => label.test(b.textContent));
    if (btn) { await this.moveTo(btn); await this.click(btn); }
    await sleep(this.dur(600));
    if (["cancel_order", "request_return", "create_support_ticket"].includes(a.tool) && !a.replay) { S.lastRoute = null; route(); }
  },

  async doSubs(a) {
    this.narrate("🔁", a.tool === "predict_runout" ? "Predicting when your essentials run out" : "Opening Subscribe & Save");
    closeOverlays();
    S.lastRoute = null;
    nav("#/subscriptions");
    const el = await this.waitFor("#main .sub-card, #main .runout-item", 3000);
    if (el) { await this.moveTo(el); this.focus(el, 1200); }
    await sleep(this.dur(500));
  },
};

window.Live = Live;
window.Voice = Voice;
document.addEventListener("DOMContentLoaded", () => {
  const t = $("live-toggle");
  if (t) t.addEventListener("click", () => Live.enable(!S.liveMode));
  window.addEventListener("resize", () => { if (!$("ghost").hidden && !Live.running) $("ghost").hidden = true; });
});
