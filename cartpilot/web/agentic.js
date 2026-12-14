/* Storefront pieces for: inventory holds, GST split, cart budget ledger, shopper memory and semantic search.
   Loaded before store.js; uses h(), ico(), inr(), call(), toast(), ask(), S, setCart(), openProduct(), thumb(). */

// ---------------------------------------------------------------- inventory hold countdown
function holdBadge(hold) {
  if (!hold) return null;
  const end = Date.now() + hold.seconds_left * 1000;
  const t = h("b", {});
  const el = h("div", { class: "hold-badge", title: "These units are held for you. Nobody else can buy them until the timer ends." },
    ico("shieldCheck", 15), h("span", {}, `${hold.units} unit${hold.units > 1 ? "s" : ""} reserved for you · `), t);
  const tick = () => {
    const s = Math.max(0, Math.round((end - Date.now()) / 1000));
    t.textContent = s ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : "expired - re-checks stock on approve";
    el.classList.toggle("low", s < 120);
    if (s && el.isConnected !== false) setTimeout(tick, 1000);
  };
  tick();
  return el;
}

// ---------------------------------------------------------------- GST (prices are GST-inclusive)
function gstLine(tax) {
  if (!tax || !tax.included) return null;
  const slabs = (tax.slabs || []).map((s) => `${s.rate}%: ${inr(Math.round(s.amount))}`).join(" · ");
  return h("div", { class: "ln gst", title: tax.note || "" }, h("span", {}, "Includes GST ", h("span", { class: "tiny muted" }, slabs ? `(${slabs})` : "")),
    h("span", {}, inr(Math.round(tax.included))));
}

// ---------------------------------------------------------------- budget ledger
function budgetMeter(b) {
  const cls = b.status === "over" ? "over" : b.status === "close" ? "close" : "ok";
  return h("div", { class: "bud-meter " + cls },
    h("div", { class: "bud-top" }, h("b", {}, b.over ? `${inr(b.over)} over budget` : `${inr(b.left)} left`),
      h("span", { class: "small muted" }, `${inr(b.used)} of ${inr(b.cap)}`)),
    h("div", { class: "bud-track" }, h("span", { style: `width:${Math.min(100, b.pct)}%` })));
}

function swapRows(sw, after) {
  if (!sw || !(sw.plan || []).length) return null;
  return h("div", { class: "bud-swaps" },
    h("div", { class: "tiny muted" }, sw.over_by ? (sw.plan.length === 1 ? "Smallest change that gets you under:" : "No single swap is enough. Best affordable picks:")
      : "Cheaper alternatives, if you want them:"),
    sw.plan.map((o) => h("div", { class: "bud-swap" },
      thumb(o.from.sku, "🛍️", "xs"), h("span", { class: "arrow" }, "→"), thumb(o.to.sku, "🛍️", "xs"),
      h("div", { class: "grow" }, h("div", { class: "small" }, h("b", {}, o.to.name)),
        h("div", { class: "tiny muted" }, `${inr(o.to.price)} · ${o.to.rating}★ (${o.rating_change >= 0 ? "+" : ""}${o.rating_change}) · instead of ${o.from.name}`)),
      h("button", { class: "btn sm", onclick: async (e) => {
        e.currentTarget.disabled = true;
        try { const c = await call("/api/cart/swap", { method: "POST", body: { from_sku: o.from.sku, to_sku: o.to.sku } });
          setCart(c); toast(`Swapped · saved ${inr(o.saving)}`, "ok", 2200); if (after) after(c); } catch (err) { toast(err.message, "bad"); }
      } }, `Swap −${inr(o.saving)}`))));
}

function budgetEditor(cart, after) {
  const b = cart.budget;
  const inp = h("input", { type: "number", min: "0", step: "100", placeholder: "e.g. 8000", value: b ? b.cap : "", "aria-label": "Cart budget in rupees" });
  const save = async (amount) => {
    try { const r = await call("/api/cart/budget", { method: "POST", body: { amount } });
      const c = await call("/api/cart"); setCart(c); if (after) after(c, r.swaps);
      toast(amount ? `Budget set to ${inr(amount)}` : "Budget removed", "ok", 1800);
    } catch (e) { toast(e.message, "bad"); }
  };
  return h("form", { class: "bud-edit", onsubmit: (e) => { e.preventDefault(); save(Number(inp.value || 0)); } },
    h("span", { class: "small" }, "₹"), inp, h("button", { class: "btn sm", type: "submit" }, b ? "Update" : "Set budget"),
    b ? h("button", { class: "btn link small", type: "button", onclick: () => save(0) }, "Remove") : null);
}

// cart drawer section
function budgetSlot(cart) {
  const box = h("div", { class: "bud-slot" });
  const draw = (c, swaps) => {
    const b = c.budget;
    const head = h("div", { class: "bud-head" }, ico("cash", 16), h("b", { class: "grow" }, "Budget"),
      b ? null : h("span", { class: "tiny muted" }, "Cap the whole cart; your agent keeps you under it"));
    box.replaceChildren(head, b ? budgetMeter(b) : null, budgetEditor(c, draw));
    if (b && b.over) {
      const slot = h("div", {});
      box.append(slot);
      (swaps ? Promise.resolve(swaps) : call("/api/cart/budget/swaps")).then((sw) => {
        slot.replaceChildren(swapRows(sw, (c2) => draw(c2)) || h("div", { class: "tiny muted" }, "No cheaper same-kind items with similar ratings. Remove an item to get under."));
      }).catch(() => {});
    }
  };
  draw(cart);
  return box;
}

// chat block {type:"budget", cart, swaps}
function budgetBlock(b) {
  const c = b.cart || {};
  if (!c.budget) return h("div", { class: "bcard" }, h("div", { class: "head" }, ico("cash", 16), h("span", { class: "grow" }, "Budget removed")));
  const box = h("div", { class: "bcard bud-card" });
  const draw = (cart, sw) => box.replaceChildren(
    h("div", { class: "head" }, ico("cash", 16), h("span", { class: "grow" }, `Cart budget ${inr(cart.budget.cap)}`),
      h("span", { class: "badge " + (cart.budget.over ? "warn" : "ok") }, cart.budget.over ? "over" : "on track")),
    budgetMeter(cart.budget), swapRows(sw, (c2) => draw(c2, null)));
  draw(c, b.swaps);
  return box;
}

// ---------------------------------------------------------------- shopper memory
const MEM_ICON = { reviews_critical: "🔍", brand_avoid: "🚫", brand_like: "💙", size: "📏", diet: "🥗", delivery: "⚡", goal: "🎯", note: "📝" };

function memoryChip(m) {
  return h("span", { class: "mem-chip", title: m.said ? `You said: “${m.said}”` : "" }, h("span", {}, MEM_ICON[m.kind] || "🧠"), m.text);
}

function memoryBlock(b) {
  const head = b.saved ? `Memory updated${b.replaced ? " (replaced: " + b.replaced + ")" : ""}` : b.forgotten ? "Forgotten" : "What I remember about you";
  return h("div", { class: "bcard mem-card" },
    h("div", { class: "head" }, h("span", {}, "🧠"), h("span", { class: "grow" }, head),
      h("a", { class: "btn link small", href: "#/memory" }, "Manage")),
    b.saved ? h("div", { class: "mem-new" }, memoryChip(b.saved), h("span", { class: "tiny muted" }, b.saved.effect || "")) : null,
    b.forgotten && b.forgotten.length ? h("div", { class: "small muted" }, "Removed: " + b.forgotten.join(", ")) : null,
    (b.memory || []).length ? h("div", { class: "mem-list" }, b.memory.map(memoryChip)) : h("div", { class: "tiny muted" }, "Nothing saved yet."));
}

async function showMemory() {
  const main = $("main");
  const list = h("div", { class: "mem-rows" });
  const draw = (items) => list.replaceChildren(...(items.length ? items.map((m) => h("div", { class: "mem-row" },
    h("span", { class: "mem-ic" }, MEM_ICON[m.kind] || "🧠"),
    h("div", { class: "grow" }, h("b", {}, m.text), h("div", { class: "tiny muted" }, `${m.effect ? m.effect[0].toUpperCase() + m.effect.slice(1) + " · " : ""}you said “${m.said}” · ${m.source}`)),
    h("button", { class: "btn sm", onclick: async () => { try { draw((await call(`/api/memory/${m.id}`, { method: "DELETE" })).memory); toast("Forgotten", "ok", 1500); } catch (e) { toast(e.message, "bad"); } } }, "Forget")))
    : [h("div", { class: "empty" }, h("div", { class: "big" }, "🧠"), h("p", {}, "Nothing remembered yet. Tell Pilot a lasting preference in chat, or add one below."))]));
  const inp = h("input", { placeholder: "e.g. Always show critical reviews first · Never show me boAt · My shoe size is 9", maxlength: "160" });
  main.replaceChildren(h("div", { class: "page", style: "max-width:900px" },
    h("div", { class: "crumbs small" }, h("a", { href: "#/account" }, "Your account"), " › ", h("b", {}, "Pilot's memory")),
    h("h1", { class: "page-title" }, "What Pilot remembers about you"),
    h("p", { class: "small muted" }, "Preferences you stated once. Every agent uses them: search ranking, review order, size filters, delivery speed and shortlists. Nothing is inferred behind your back; delete anything any time."),
    h("form", { class: "mem-add", onsubmit: async (e) => { e.preventDefault();
      try { const r = await call("/api/memory", { method: "POST", body: { statement: inp.value } }); inp.value = ""; draw(r.memory); toast("🧠 " + r.saved.text, "ok", 2200); }
      catch (err) { toast(err.message, "bad", 4000); } } }, inp, h("button", { class: "btn primary", type: "submit" }, "Remember")),
    list));
  try { draw((await call("/api/memory")).memory); } catch (e) { list.replaceChildren(h("div", { class: "err" }, e.message)); }
}

// ---------------------------------------------------------------- semantic search banner
function semanticBanner(res) {
  const s = res && res.semantic;
  if (!s || (!s.need && !s.meaning_matches)) return null;
  return h("div", { class: "sem-banner" }, h("span", { class: "sem-ic" }, "🧠"),
    h("div", { class: "grow" },
      s.need ? h("div", {}, "Searching by meaning: ", h("b", {}, s.need), " → ", h("span", { class: "tagchip" }, s.expanded_to), s.kind ? h("span", { class: "small muted" }, ` · showing ${s.kind} first`) : null)
        : h("div", {}, h("b", {}, `${s.meaning_matches} result${s.meaning_matches === 1 ? "" : "s"} found by meaning`), " (no shared keywords)"),
      h("div", { class: "tiny muted" }, "Semantic search: need → product concepts + LSA embeddings learned from the catalogue, blended with keyword relevance.")));
}
