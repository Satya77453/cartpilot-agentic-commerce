/* CartPilot shopper app. */
"use strict";

const state = { profile: null, sessionId: null, busy: false, traceCount: 0, approvalOpen: null };

const SUGGESTIONS = {
  cust_priya: [
    "I need waterproof running shoes in UK size 7 under ₹4,000, delivered within 3 days",
    "Vegan chocolate protein powder, at least 1 kg, rated 4 stars or more, under ₹3,000",
    "When will my headphones arrive?",
    "Why is my rain jacket delayed?",
    "Set up a monthly refill of the green tea I bought",
    "Show me a waterproof bluetooth speaker",
    "Buy the Novabook Air 14 laptop",
  ],
  cust_arjun: [
    "Noise-cancelling over-ear headphones with at least 30 hours battery under ₹10,000, not Sonique",
    "Add the first one to my cart and negotiate a better price",
    "Buy an air fryer of 4 litres or more under ₹7,000 delivered by tomorrow",
    "Smartwatch with GPS and an AMOLED display under ₹12,000, rating 4.2 or higher",
    "I'd like to return the Wavecrest headphones, the sound is muffled",
    "Cancel order ORD-2001",
  ],
  cust_meera: [
    "Get me 2 packs of size M hypoallergenic diapers, total budget ₹1,800",
    "A BPA-free stainless steel water bottle, 1 litre, in blue, below ₹900",
    "Eco-friendly non-slip yoga mat, at least 6mm thick, under ₹1,500",
    "My air fryer arrived damaged",
    "Am I running low on anything?",
    "Pause my diaper subscription",
  ],
};

const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------- login
async function showLogin() {
  $("app").hidden = true;
  $("login").hidden = false;
  const data = await api("/api/personas");
  const list = $("persona-list");
  list.replaceChildren();
  for (const p of data.personas.filter((x) => x.role === "shopper")) {
    list.append(h("button", { class: "persona", onclick: () => login(p.id) },
      h("span", { class: "avatar" }, p.avatar),
      h("span", { class: "p-body" }, h("strong", {}, p.name), h("span", { class: "muted small" }, `${p.city} · ${p.tier} member`),
        h("span", { class: "small" }, p.persona))));
  }
}

async function login(personaId) {
  const res = await api("/api/login", { method: "POST", body: { persona: personaId } });
  CP.setToken(res.token);
  sessionStorage.setItem("cp_persona", personaId);
  state.sessionId = "s" + Math.random().toString(36).slice(2, 10);
  sessionStorage.setItem("cp_session", state.sessionId);
  await enterApp(res.profile);
}

async function enterApp(profile) {
  state.profile = profile;
  $("login").hidden = true;
  $("app").hidden = false;
  $("who").replaceChildren(h("span", { class: "avatar sm" }, profile.avatar), h("span", {}, profile.name.split(" ")[0]));
  $("messages").replaceChildren();
  $("panel-trace").replaceChildren(h("p", { class: "muted small" }, "Every plan, hand-off, tool call, policy decision and guardrail appears here in real time."));
  renderSuggestions();
  addAssistant(`Hi ${profile.name.split(" ")[0]}! Tell me what you need in one sentence and I'll find verified options, ` +
    `negotiate, and prepare checkout for **your approval**. I can also track orders, handle returns and manage refills.`);
  refreshAll();
}

// ------------------------------------------------------------- messages
/** Suggestions come from the server: follow-ups for the last answer, or starters from the shopper's live state. */
async function renderSuggestions(items) {
  if (!items) {
    try { items = (await api("/api/suggestions")).suggestions; } catch (_) { items = null; }
  }
  const list = items && items.length ? items.map((x) => ({ label: `${x.icon} ${x.label}`, prompt: x.prompt }))
    : (SUGGESTIONS[state.profile.id] || []).map((t) => ({ label: t, prompt: t }));
  $("suggestions").replaceChildren(...list.map((x) => h("button", { class: "chip", title: x.prompt, onclick: () => send(x.prompt) }, x.label)));
}

function addUser(text) {
  $("messages").append(h("div", { class: "msg user" }, h("div", { class: "bubble" }, text)));
  scrollChat();
}

function addAssistant(text, blocks = [], meta = null) {
  const body = h("div", { class: "bubble" }, md(text));
  for (const b of blocks) {
    const node = renderBlock(b);
    if (node) body.append(node);
  }
  if (meta) body.append(h("div", { class: "meta" }, meta));
  const msg = h("div", { class: "msg bot" }, h("div", { class: "avatar bot" }, "🛒"), body);
  $("messages").append(msg);
  scrollChat();
  return msg;
}

function scrollChat() { const m = $("messages"); m.scrollTop = m.scrollHeight; }

async function send(text) {
  text = (text || "").trim();
  if (!text || state.busy) return;
  state.busy = true;
  $("send").disabled = true;
  $("input").value = "";
  addUser(text);
  const thinking = h("div", { class: "msg bot thinking" }, h("div", { class: "avatar bot" }, "🛒"),
    h("div", { class: "bubble" }, h("span", { class: "dots" }, h("i"), h("i"), h("i")), h("span", { class: "muted small", id: "thinking-label" }, " agents at work…")));
  $("messages").append(thinking);
  scrollChat();
  startTraceGroup(text);
  try {
    let result = null;
    await apiStream("/api/chat", { message: text, session_id: state.sessionId, stream: true }, (ev, data) => {
      if (ev === "trace") {
        addTrace(data);
        const lbl = document.getElementById("thinking-label");
        if (lbl) lbl.textContent = ` ${data.agent_label}: ${data.title}`;
      } else if (ev === "result") result = data;
      else if (ev === "error") throw new Error(data.error);
    });
    thinking.remove();
    if (result) {
      state.sessionId = result.session_id;
      const meta = `${result.usage.tool_calls} tool call(s)`;
      addAssistant(result.text, result.blocks, meta);
      renderCart(result.cart);
      renderSuggestions(result.suggestions && result.suggestions.length ? result.suggestions : undefined);
    }
  } catch (e) {
    thinking.remove();
    addAssistant("⚠️ " + e.message);
  } finally {
    state.busy = false;
    $("send").disabled = false;
    refreshMetrics();
  }
}

// --------------------------------------------------------------- blocks
function renderBlock(b) {
  switch (b.type) {
    case "products": return productsBlock(b);
    case "question": return h("div", { class: "block question" }, h("div", { class: "q" }, "❓ " + b.question),
      h("div", { class: "chips" }, (b.options || []).map((o) => h("button", { class: "chip", onclick: () => send(o) }, o))));
    case "cart": return cartMini(b.cart);
    case "negotiation": return negotiationBlock(b);
    case "approval": return approvalInline(b);
    case "order": return orderCard(b.order);
    case "orders": return h("div", { class: "block" }, b.orders.map(orderRow));
    case "subscriptions": return h("div", { class: "block" }, b.subscriptions.map(subRow));
    case "runout": return runoutBlock(b.items);
    case "ticket": return h("div", { class: "block card ticket" }, h("div", { class: "row" }, h("strong", {}, "🎫 " + b.ticket.id),
      h("span", { class: "badge " + (b.ticket.status === "escalated" ? "warn" : "ok") }, b.ticket.status)),
      h("div", { class: "small" }, b.ticket.resolution));
    case "return": return h("div", { class: "block card" }, h("div", { class: "row" }, h("strong", {}, "↩️ " + b.return.rma),
      h("span", { class: "badge " + (b.return.return_status === "pending_review" ? "warn" : "ok") }, b.return.return_status.replace("_", " "))),
      h("div", { class: "small" }, `Refund ${inr(b.return.refund_amount)} · ${b.return.next_steps}`),
      policyList(b.return.policy.trace));
    default: return null;
  }
}

function productsBlock(b) {
  const wrap = h("div", { class: "block" });
  const c = b.constraints || {};
  const chips = [];
  if (c.subcategory) chips.push(c.subcategory.replace(/_/g, " "));
  for (const [k, v] of Object.entries(c.required || {})) chips.push(v === true ? k.replace(/_/g, " ") : `${k.replace(/_/g, " ")}: ${v}`);
  for (const [k, v] of Object.entries(c.min || {})) chips.push(`${k.replace(/_/g, " ")} ≥ ${v}`);
  for (const [k, v] of Object.entries(c.max || {})) chips.push(`${k.replace(/_/g, " ")} ≤ ${v}`);
  if (c.max_price) chips.push(`≤ ${inr(c.max_price)}${c.quantity > 1 ? " for " + c.quantity : ""}`);
  if (c.rating_min) chips.push(`${c.rating_min}★+`);
  for (const x of c.brands_exclude || []) chips.push("not " + x);
  if (c.deliver_within_days) chips.push(`delivery ≤ ${c.deliver_within_days}d to ${c.pincode || "you"}`);
  if (chips.length) wrap.append(h("div", { class: "understood" }, h("span", { class: "muted small" }, "Understood: "), chips.map((x) => h("span", { class: "tagchip" }, x))));
  const grid = h("div", { class: "products" });
  for (const p of b.items) {
    const off = p.mrp > p.price ? Math.round(100 * (1 - p.price / p.mrp)) : 0;
    grid.append(h("div", { class: "product" },
      h("div", { class: "thumb" }, p.emoji || "🛍️"),
      h("div", { class: "p-name" }, p.name),
      h("div", { class: "p-brand muted small" }, `${p.brand} · ${p.sku}`),
      h("div", { class: "price" }, inr(p.price), off ? h("span", { class: "mrp" }, inr(p.mrp)) : null, off ? h("span", { class: "off" }, off + "% off") : null),
      h("div", { class: "small" }, h("span", { class: "stars" }, stars(p.rating)), ` ${p.rating} (${p.reviews})`),
      h("div", { class: "small eta" }, p.in_stock ? `🚚 arrives ${fmtDate(p.delivery_eta)}` : "out of stock"),
      h("div", { class: "checks" }, (p.compliance || []).map((x) => h("span", { class: "check " + (x.ok ? "ok" : "bad"), title: x.detail }, (x.ok ? "✓ " : "✗ ") + x.label))),
      p.reason ? h("div", { class: "reason small" }, "💡 " + p.reason) : null,
      h("div", { class: "p-actions" },
        h("button", { class: "btn small", onclick: () => addToCart(p.sku) }, "Add to cart"),
        h("button", { class: "btn small primary", onclick: () => send(`buy ${p.sku}`) }, "Buy now"))));
  }
  wrap.append(grid);
  if (b.rejected && b.rejected.length) {
    wrap.append(h("div", { class: "verifier-note" }, "🛡️ Verifier removed " + b.rejected.length + " suggestion(s): " +
      b.rejected.map((r) => `${r.sku} (${r.reason})`).join("; ")));
  }
  return wrap;
}

function cartMini(cart) {
  if (!cart || !cart.items || !cart.items.length) return null;
  return h("div", { class: "block card cartmini" },
    h("div", { class: "row" }, h("strong", {}, `🛒 Cart · ${cart.item_count} item(s)`), h("strong", {}, inr(cart.total))),
    cart.discount ? h("div", { class: "small good" }, `You save ${inr(cart.discount)}` + (cart.coupon ? ` (coupon ${cart.coupon.code})` : "") + (cart.negotiated ? " incl. negotiated discount" : "")) : null,
    h("div", { class: "row end" }, h("button", { class: "btn small primary", onclick: () => send("checkout my cart") }, "Checkout")));
}

function negotiationBlock(b) {
  return h("div", { class: "block card nego" },
    h("div", { class: "row" }, h("strong", {}, "🤝 Agent-to-agent negotiation"), h("span", { class: "badge ok" }, `saved ${inr(b.savings)}`)),
    b.log.map((r) => h("div", { class: "nego-round" },
      h("div", { class: "nego-line shopper" }, h("span", { class: "who" }, "🛒 Shopper agent"), r.shopper_agent),
      h("div", { class: "nego-line merchant" }, h("span", { class: "who" }, "🏪 Merchant agent"), r.merchant_agent.replace(/^Merchant agent:\s*/, "")))),
    h("div", { class: "small muted" }, "Merchant concessions are bounded by a hidden margin floor - no prompt can push the price below it."));
}

function policyList(trace) {
  const icon = { ALLOW: "✓", REQUIRE_APPROVAL: "✋", REQUIRE_STEP_UP: "🔐", REQUIRE_KYC: "🪪", ESCALATE: "👤", DENY: "⛔" };
  return h("ul", { class: "policy" }, (trace || []).map((t) =>
    h("li", { class: "pol " + t.outcome.toLowerCase() }, h("span", { class: "pi" }, icon[t.outcome] || "•"), h("span", {}, t.message), h("code", {}, t.rule))));
}

function approvalInline(b) {
  const card = h("div", { class: "block card approval-inline" });
  if (b.kind === "subscription") {
    const s = b.subscription;
    card.append(h("div", { class: "row" }, h("strong", {}, "🔁 Authorise standing order"), h("span", { class: "badge" }, "Trusted Surface")),
      h("div", {}, `${s.name} ×${s.qty} every ${s.interval_days} days · max ${inr(s.max_amount)} per delivery · up to ${s.max_occurrences} deliveries`),
      h("div", { class: "small muted" }, "Signing creates an open mandate (Ed25519). CartPilot can then reorder only this item, within this cap, on this schedule."),
      h("div", { class: "row end" }, h("button", { class: "btn primary", onclick: () => authorizeSub(s.id, card) }, "Authorise")));
    return card;
  }
  const c = b.checkout;
  card.append(h("div", { class: "row" }, h("strong", {}, "🛡️ Approval required"), h("strong", {}, inr(c.total))),
    h("div", { class: "small" }, `${c.items.length} item(s) · ${c.shipping.label}, ${c.shipping.city} · by ${fmtDate(c.shipping.eta)} · ${c.payment_method.label}`),
    h("div", { class: "row end" }, h("button", { class: "btn primary", onclick: () => openApproval(b) }, "Review & approve")));
  if (b.demo_sms) toast("📱 " + b.demo_sms, "sms", 12000);
  setTimeout(() => openApproval(b), 350);
  return card;
}

// ------------------------------------------------------- trusted surface
function openApproval(b) {
  const c = b.checkout;
  state.approvalOpen = c.checkout_id;
  const needsOtp = (c.policy.requirements || []).includes("otp");
  const otp = h("input", { class: "otp", maxlength: "6", inputmode: "numeric", placeholder: "6-digit passcode", autocomplete: "one-time-code" });
  const err = h("div", { class: "err small" });
  const approveBtn = h("button", { class: "btn primary big" }, `Approve & pay ${inr(c.total)}`);
  const card = $("modal-card");
  card.replaceChildren(
    h("div", { class: "ts-head" }, h("span", { class: "ts-shield" }, "🛡️"), h("div", {},
      h("div", { class: "ts-title" }, "Trusted Surface · Purchase approval"),
      h("div", { class: "small muted" }, "This screen is deterministic code - the AI cannot click it, change it, or sign for you."))),
    h("table", { class: "items" }, c.items.map((li) => h("tr", {}, h("td", {}, `${li.name} ×${li.qty}`), h("td", { class: "r" }, inr(li.line_total))))),
    h("table", { class: "totals" },
      h("tr", {}, h("td", {}, "Subtotal"), h("td", { class: "r" }, inr(c.totals.subtotal))),
      c.totals.coupon ? h("tr", { class: "good" }, h("td", {}, "Coupon"), h("td", { class: "r" }, "-" + inr(c.totals.coupon))) : null,
      c.totals.negotiated ? h("tr", { class: "good" }, h("td", {}, "Negotiated discount"), h("td", { class: "r" }, "-" + inr(c.totals.negotiated))) : null,
      h("tr", {}, h("td", {}, "Shipping (" + c.shipping.speed + ")"), h("td", { class: "r" }, c.totals.shipping ? inr(c.totals.shipping) : "Free")),
      h("tr", { class: "grand" }, h("td", {}, "Total"), h("td", { class: "r" }, inr(c.total)))),
    h("div", { class: "small" }, `📍 ${c.shipping.label} · ${c.shipping.city} ${c.shipping.pincode} · arrives ${fmtDate(c.shipping.eta)}`),
    h("div", { class: "small" }, `💳 ${c.payment_method.label}`),
    h("details", { class: "policy-box", open: true }, h("summary", {}, `Guardian policy checks · ${c.policy.decision.replace(/_/g, " ")}`), policyList(c.policy.trace)),
    h("div", { class: "small muted mono" }, `Merchant-signed checkout ${c.checkout_id} · EdDSA sig …${c.merchant_signature} · expires in ${c.expires_in_min} min`),
    needsOtp ? h("div", { class: "otp-row" }, h("label", { class: "small" }, "One-time passcode (step-up verification)"), otp) : null,
    err,
    h("div", { class: "row end gap" },
      h("button", { class: "btn ghost", onclick: () => rejectApproval(c.checkout_id) }, "Reject"),
      approveBtn));
  approveBtn.addEventListener("click", async () => {
    approveBtn.disabled = true;
    err.textContent = "";
    try {
      const res = await api(`/api/approvals/${c.checkout_id}/approve`, { method: "POST", body: { otp: otp.value, session_id: state.sessionId } });
      if (!res.ok) {
        err.textContent = res.message;
        if (res.alternatives && res.alternatives.length) {
          err.append(h("div", { class: "row gap" }, res.alternatives.map((a) =>
            h("button", { class: "btn small", onclick: () => switchPayment(c.checkout_id, a.id) }, "Pay with " + a.label))));
        }
        approveBtn.disabled = false;
        return;
      }
      closeModal();
      const blocks = [{ type: "order", order: res.order }];
      addAssistant(res.message, blocks);
      if (res.effort) showEffort(res.effort);
      refreshAll();
    } catch (e) { err.textContent = e.message; approveBtn.disabled = false; }
  });
  $("modal").hidden = false;
  if (needsOtp) setTimeout(() => otp.focus(), 50);
}

function showEffort(e) {
  const r = e.reduction;
  addAssistant(`⏱ **Effort saved:** ${r.actions_saved} fewer actions and ~${Math.max(0, Math.round(r.seconds_saved))}s vs. manual shopping ` +
    `(**${r.time_pct}% less time**, ${r.actions_pct}% fewer actions). Manual baseline: ${e.manual.actions} actions incl. ${e.manual.pages_opened} product pages.`);
}

async function switchPayment(checkoutId, pmId) {
  const res = await api(`/api/approvals/${checkoutId}/switch-payment`, { method: "POST", body: { payment_method_id: pmId, session_id: state.sessionId } });
  openApproval(res.block);
}

async function rejectApproval(id) {
  await api(`/api/approvals/${id}/reject`, { method: "POST", body: { session_id: state.sessionId } });
  closeModal();
  addAssistant("Approval declined - nothing was charged.");
}

async function authorizeSub(id, card) {
  const res = await api(`/api/subscriptions/${id}/authorize`, { method: "POST", body: { session_id: state.sessionId } });
  card.replaceChildren(h("div", { class: "good" }, "✓ Authorised"));
  addAssistant(res.message);
  refreshAll();
}

function closeModal() { $("modal").hidden = true; state.approvalOpen = null; }

// ------------------------------------------------------- order rendering
function statusBadge(s, label) {
  const cls = { delivered: "ok", delayed: "warn", cancelled: "muted", refunded: "muted", out_for_delivery: "info" }[s] || "info";
  return h("span", { class: "badge " + cls }, label || s);
}

function orderCard(o) {
  return h("div", { class: "block card order" },
    h("div", { class: "row" }, h("strong", {}, "📦 " + o.order_id), statusBadge(o.status, o.status_label)),
    h("div", { class: "small" }, o.items.join(", ")),
    o.delayed ? h("div", { class: "warnbox small" }, `⚠️ ${o.delay_reason} · new ETA ${fmtDate(o.eta)} (was ${fmtDate(o.original_eta)})`) : null,
    h("div", { class: "small muted" }, `${o.carrier || ""} ${o.tracking_number || ""} · total ${inr(o.total)} · ETA ${fmtDate(o.eta)}`),
    o.timeline ? h("ol", { class: "timeline" }, o.timeline.map((t) => h("li", {}, h("span", { class: "t-status" }, t.status), h("span", { class: "t-at small muted" }, t.at), t.note ? h("span", { class: "small" }, " · " + t.note) : null))) : null);
}

function orderRow(o) {
  return h("div", { class: "row line" }, h("span", {}, h("strong", {}, o.order_id), " · " + o.items.join(", ")), statusBadge(o.status, o.status_label));
}

function subRow(s) {
  return h("div", { class: "row line" }, h("span", {}, h("strong", {}, s.name), ` ×${s.qty} · every ${s.interval_days}d · next ${fmtDate(s.next_date)}`),
    h("span", { class: "badge " + (s.status === "active" ? "ok" : "muted") }, s.status.replace("_", " ")));
}

function runoutBlock(items) {
  return h("div", { class: "block card" }, h("strong", {}, "🔮 Run-out forecast"), items.map((i) => {
    const pct = Math.max(4, Math.min(100, (i.days_left / 30) * 100));
    return h("div", { class: "runout" }, h("div", { class: "row" }, h("span", { class: "small" }, i.name), h("span", { class: "small " + (i.running_low ? "bad" : "") }, `${i.days_left}d left`)),
      h("div", { class: "bar" }, h("span", { style: `width:${pct}%`, class: i.running_low ? "low" : "" })),
      h("div", { class: "small muted" }, i.covered_by_subscription ? `refill scheduled ${fmtDate(i.next_delivery)}` : "no subscription"));
  }));
}

// ------------------------------------------------------------- side panels
function startTraceGroup(text) {
  const panel = $("panel-trace");
  if (panel.querySelector("p.muted")) panel.replaceChildren();
  panel.prepend(h("div", { class: "trace-group" }, h("div", { class: "trace-head small" }, "💬 " + text.slice(0, 80))));
}

function addTrace(ev) {
  const group = $("panel-trace").querySelector(".trace-group");
  if (!group) return;
  const detail = ev.detail === null || ev.detail === undefined ? null : (typeof ev.detail === "string" ? ev.detail : JSON.stringify(ev.detail, null, 1));
  const extras = [];
  if (ev.ms !== undefined) extras.push(`${ev.ms} ms`);
  group.append(h("div", { class: "trace " + ev.kind },
    h("div", { class: "row" }, h("span", {}, h("span", { class: "t-emoji" }, ev.emoji), h("strong", {}, ev.agent_label), " · ", ev.title),
      h("span", { class: "small muted" }, extras.join(" · "))),
    detail ? h("details", {}, h("summary", { class: "small muted" }, "details"), h("pre", {}, detail)) : null));
}

function renderCart(cart) {
  const panel = $("panel-cart");
  $("cart-count").textContent = cart ? cart.item_count : 0;
  if (!cart || !cart.items.length) { panel.replaceChildren(h("p", { class: "muted" }, "Your cart is empty.")); return; }
  panel.replaceChildren(
    cart.items.map((li) => h("div", { class: "row line" },
      h("span", {}, `${li.emoji} ${li.name}`),
      h("span", { class: "qty" },
        h("button", { class: "icon-btn sm", onclick: () => setQty(li.sku, li.qty - 1) }, "−"), ` ${li.qty} `,
        h("button", { class: "icon-btn sm", onclick: () => setQty(li.sku, li.qty + 1) }, "+"),
        h("strong", { class: "r" }, inr(li.line_total))))),
    h("table", { class: "totals" },
      h("tr", {}, h("td", {}, "Subtotal"), h("td", { class: "r" }, inr(cart.subtotal))),
      cart.coupon ? h("tr", { class: "good" }, h("td", {}, "Coupon " + cart.coupon.code), h("td", { class: "r" }, "-" + inr(cart.coupon.saving))) : null,
      cart.negotiated ? h("tr", { class: "good" }, h("td", {}, "Negotiated"), h("td", { class: "r" }, "-" + inr(cart.negotiated.amount))) : null,
      h("tr", {}, h("td", {}, "Shipping"), h("td", { class: "r" }, cart.shipping ? inr(cart.shipping) : "Free")),
      h("tr", { class: "grand" }, h("td", {}, "Total"), h("td", { class: "r" }, inr(cart.total)))),
    h("div", { class: "row gap" },
      h("button", { class: "btn small", onclick: () => send("negotiate a better price for my cart") }, "🤝 Negotiate"),
      h("button", { class: "btn small primary", onclick: () => send("checkout my cart") }, "Checkout")));
}

async function setQty(sku, qty) {
  const cart = await api(`/api/cart/items/${sku}`, { method: qty <= 0 ? "DELETE" : "PUT", body: qty <= 0 ? undefined : { qty } });
  renderCart(cart);
}

async function addToCart(sku) {
  try {
    const cart = await api("/api/cart/items", { method: "POST", body: { sku, qty: 1 } });
    renderCart(cart);
    toast("Added to cart", "ok", 2000);
  } catch (e) { toast(e.message, "bad"); }
}

async function refreshPanels() {
  const [orders, subs, rules, cart] = await Promise.all([api("/api/orders"), api("/api/subscriptions"), api("/api/guardrails"), api("/api/cart")]);
  renderCart(cart);
  $("panel-orders").replaceChildren(...orders.orders.map((o) =>
    h("div", { class: "card order-mini", onclick: () => send(`track ${o.order_id}`) },
      h("div", { class: "row" }, h("strong", {}, o.order_id), statusBadge(o.status, o.status_label)),
      h("div", { class: "small" }, o.items.join(", ")),
      h("div", { class: "small muted" }, `${inr(o.total)} · ETA ${fmtDate(o.eta)}` + (o.source === "replenishment" ? " · 🔁 auto-refill" : "")))));
  $("panel-subs").replaceChildren(...(subs.subscriptions.length ? subs.subscriptions.map((s) =>
    h("div", { class: "card" }, subRow(s), h("div", { class: "row gap" },
      h("button", { class: "btn small", onclick: () => send(`skip ${s.id}`) }, "Skip next"),
      s.status === "paused" ? h("button", { class: "btn small", onclick: () => send(`resume ${s.id}`) }, "Resume")
        : h("button", { class: "btn small", onclick: () => send(`pause ${s.id}`) }, "Pause"),
      h("span", { class: "small muted" }, s.authorized ? "🔏 open mandate signed" : "awaiting authorisation")))) : [h("p", { class: "muted" }, "No subscriptions yet.")]));
  renderRules(rules.guardrails);
}

function renderRules(g) {
  const field = (key, label) => h("label", { class: "field" }, h("span", {}, label), h("input", { type: "number", name: key, value: g[key] ?? "", min: "0", step: "100" }));
  const cats = ["electronics", "home_kitchen", "grocery", "household", "personal_care", "baby", "pet", "sports", "fashion"];
  const form = h("form", { class: "rules" },
    h("p", { class: "small muted" }, "Your agent's spending rules. The Guardian enforces them deterministically on every checkout."),
    field("per_order_limit", "Per-order limit (₹)"), field("monthly_limit", "Monthly limit (₹)"),
    field("step_up_threshold", "Ask for passcode above (₹)"), field("auto_approve_replenishment_max", "Auto-approve refills up to (₹)"),
    h("div", { class: "small" }, "Block categories for my agent:"),
    h("div", { class: "cats" }, cats.map((c) => h("label", { class: "cat" }, h("input", { type: "checkbox", value: c, checked: (g.blocked_categories || []).includes(c) }), c.replace("_", " ")))),
    h("div", { class: "small muted" }, "Identity verified (KYC): " + (state.profile.kyc_verified ? "yes" : "no")),
    h("button", { class: "btn primary small", type: "submit" }, "Save guardrails"));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = {};
    for (const inp of form.querySelectorAll("input[type=number]")) body[inp.name] = Number(inp.value);
    body.blocked_categories = [...form.querySelectorAll(".cats input:checked")].map((x) => x.value);
    await api("/api/guardrails", { method: "PUT", body });
    toast("Guardrails saved and audited", "ok");
  });
  $("panel-rules").replaceChildren(form);
}

async function refreshMetrics() {
  try {
    const m = await api("/api/metrics");
    $("effort-pill").textContent = `⏱ ${m.effort_minutes_saved} min saved` + (m.avg_effort_reduction_pct ? ` · −${m.avg_effort_reduction_pct}% effort` : "");
  } catch (_) {}
}

async function refreshNotifications() {
  try {
    const { notifications } = await api("/api/notifications");
    const unread = notifications.filter((n) => !n.read).length;
    $("bell-count").hidden = !unread;
    $("bell-count").textContent = unread;
    $("notif-panel").replaceChildren(...(notifications.length ? notifications.map((n) =>
      h("div", { class: "notif" }, h("strong", {}, n.title), h("div", { class: "small" }, n.body),
        h("div", { class: "small muted" }, new Date(n.ts).toLocaleString("en-IN")),
        n.action && n.action.type === "approve_checkout" ? h("button", { class: "btn small primary", onclick: () => openApprovalById(n.action.checkout_id) }, "Review") : null))
      : [h("p", { class: "muted small" }, "No notifications yet.")]));
  } catch (_) {}
}

async function openApprovalById(id) {
  $("notif-panel").hidden = true;
  const block = await api(`/api/approvals/${id}`);
  if (block.demo_sms) toast("📱 " + block.demo_sms, "sms", 12000);
  openApproval(block);
}

function refreshAll() { refreshPanels().catch(() => {}); refreshMetrics(); refreshNotifications(); }

// ------------------------------------------------------------------ wiring
document.addEventListener("DOMContentLoaded", async () => {
  $("composer").addEventListener("submit", (e) => { e.preventDefault(); send($("input").value); });
  $("input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send($("input").value); } });
  for (const t of document.querySelectorAll(".tab")) {
    t.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
      document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.id !== "panel-" + t.dataset.tab; });
    });
  }
  $("switch").addEventListener("click", () => { CP.setToken(""); showLogin(); });
  $("bell").addEventListener("click", () => { $("notif-panel").hidden = !$("notif-panel").hidden; refreshNotifications(); });
  $("modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
  setInterval(() => { if (CP.token && !$("app").hidden) { refreshNotifications(); refreshMetrics(); } }, 20000);
  if (CP.token) {
    try {
      state.sessionId = sessionStorage.getItem("cp_session");
      await enterApp(await api("/api/me"));
      return;
    } catch (_) { CP.setToken(""); }
  }
  showLogin();
});
