/* CartPilot ML recommendations in the storefront: "goes with your cart" bundles, "frequently bought together",
   similar items, "your next buy" and Shopper DNA. Models live in cartpilot/ml (association rules, Markov chain,
   BPR matrix factorisation, TF-IDF, price affinity, learned ranker). */
"use strict";

const MODEL_COLOR = { assoc: "#5b3df5", markov: "#0ea5e9", bpr: "#db2777", content: "#16a34a", price: "#f59e0b", popularity: "#64748b", rule: "#e8431f" };
const MODEL_NAME = { assoc: "Bought together", markov: "Buy next", bpr: "Your taste", content: "Similar specs", price: "Price fit", popularity: "Popular", rule: "Rule" };

const ordinal = (n) => n + (n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th");

function signalBar(signals) {
  if (!signals || !signals.length) return null;
  return h("div", { class: "sig", title: "Which models put this here" },
    h("div", { class: "sig-bar" }, signals.map((s) => h("span", { style: `flex:${s.share};background:${MODEL_COLOR[s.model] || "#999"}`, title: `${MODEL_NAME[s.model] || s.label}: ${Math.round(s.share * 100)}%` }))),
    h("div", { class: "sig-legend" }, signals.slice(0, 3).map((s) => h("span", {}, h("i", { style: `background:${MODEL_COLOR[s.model] || "#999"}` }), `${MODEL_NAME[s.model] || s.label} ${Math.round(s.share * 100)}%`))));
}

async function addMany(items, fromEl) {
  let cart = null;
  for (const it of items) {
    try { cart = await call("/api/cart/items", { method: "POST", body: { sku: it.sku, qty: 1 } }); }
    catch (e) { toast(`${it.name}: ${e.message}`, "bad"); }
  }
  if (cart) { setCart(cart); flyToCart(fromEl, `+${items.length}`); toast(`✓ Added ${items.length} item${items.length > 1 ? "s" : ""} to your cart`, "ok", 2200); }
}

// Amazon-style "Frequently bought together": anchor + picks, tick boxes, live total, one button.
function bundleCard(anchor, picks, title, opts = {}) {
  if (!picks || !picks.length) return null;
  const on = new Set(picks.map((p) => p.sku));
  const total = h("b", {});
  const btn = h("button", { class: "btn cart sm" });
  const sum = () => {
    const sel = picks.filter((p) => on.has(p.sku));
    const t = sel.reduce((n, p) => n + p.price, opts.anchorInCart ? 0 : anchor.price);
    total.textContent = inr(t);
    btn.textContent = sel.length ? `Add ${sel.length + (opts.anchorInCart ? 0 : 1)} to cart` : "Pick at least one";
    btn.disabled = !sel.length;
  };
  btn.onclick = (e) => addMany([...(opts.anchorInCart ? [] : [anchor]), ...picks.filter((p) => on.has(p.sku))], e.currentTarget);
  const tile = (p, i) => h("button", { class: "fbt-tile", onclick: () => openProduct(p.sku), title: p.name }, pimage(p), i ? null : h("span", { class: "fbt-tag" }, opts.anchorInCart ? "In cart" : "This item"));
  const node = h("section", { class: "fbt" },
    h("div", { class: "fbt-head" }, ico("spark", 16), h("b", {}, title), h("span", { class: "tiny muted grow" }, "ML bundle · learned from real and simulated baskets")),
    h("div", { class: "fbt-row" }, [anchor, ...picks].flatMap((p, i) => i ? [h("span", { class: "fbt-plus" }, "+"), tile(p, i)] : [tile(p, i)])),
    h("div", { class: "fbt-list" }, picks.map((p) => {
      const box = h("input", { type: "checkbox", checked: true });
      box.onchange = () => { box.checked ? on.add(p.sku) : on.delete(p.sku); sum(); };
      return h("label", { class: "fbt-line" }, box, h("span", { class: "grow" }, h("span", { class: "fbt-name" }, p.name), h("small", {}, p.why)), h("b", {}, inr(p.price)));
    })),
    h("div", { class: "fbt-foot" }, h("span", { class: "small" }, opts.anchorInCart ? "Adds " : "Total ", total), h("span", { class: "grow" }), btn,
      opts.negotiate ? h("button", { class: "btn sm ghost", onclick: async (e) => { await addMany(picks.filter((p) => on.has(p.sku)), e.currentTarget); ask("Negotiate a better price for my cart"); } }, "🤝 Add & negotiate") : null));
  sum();
  return node;
}

function recLine(p) {
  return h("div", { class: "rec-line" },
    h("button", { class: "rec-thumb", onclick: () => openProduct(p.sku) }, pimage(p)),
    h("div", { class: "grow stack", style: "gap:2px" },
      h("button", { class: "ptitle", style: "min-height:0", onclick: () => openProduct(p.sku) }, p.name),
      h("div", { class: "row small" }, h("b", {}, inr(p.price)), h("span", { class: "muted" }, `${p.rating}★`)),
      h("div", { class: "rec-why" }, p.why), signalBar(p.signals)),
    h("button", { class: "btn sm", onclick: (e) => addMany([p], e.currentTarget), disabled: !p.in_stock }, "+ Add"));
}

function essentialsStrip(list) {
  if (!list || !list.length) return null;
  return h("div", { class: "ess" }, list.map((e) => h("div", { class: "ess-item" },
    h("span", { class: "ess-ic" }, "⚠️"),
    h("div", { class: "grow" }, h("b", { class: "small" }, `Don't forget: ${e.kind.toLowerCase()}`), h("div", { class: "tiny muted" }, `${e.reason} (store rule, not a guess)`)),
    h("button", { class: "btn sm", onclick: (ev) => addMany([e.item], ev.currentTarget) }, `+ ${inr(e.item.price)}`))));
}

// Cart drawer section. Cached per cart contents so re-renders do not refetch.
function cartRecsSlot(cart) {
  const slot = h("div", { class: "cart-recs" });
  const key = (cart.items || []).map((i) => i.sku).sort().join(",");
  const draw = (r) => {
    if (!r || (!r.items.length && !r.bundle)) { slot.replaceChildren(); return; }
    const shown = new Set((r.bundle ? r.bundle.items : []).map((x) => x.sku));
    slot.replaceChildren(...[
      essentialsStrip(r.essentials),
      r.bundle ? bundleCard(r.bundle.anchor, r.bundle.items, r.bundle.title, { anchorInCart: true, negotiate: true }) : null,
      h("div", { class: "rec-head" }, h("b", {}, "Goes with your cart"), h("span", { class: "tiny muted" }, "Ranked by a model that learned how much to trust 6 recommenders"),
        h("button", { class: "btn link small", onclick: () => ask("What else goes with my cart?") }, "Ask Pilot why")),
      ...r.items.filter((x) => !shown.has(x.sku)).slice(0, 4).map(recLine)].filter(Boolean));
  };
  if (S.recCache && S.recCache.key === key) draw(S.recCache.data);
  else {
    slot.append(h("div", { class: "small muted" }, "Finding what goes with your cart…"));
    call("/api/recs/cart").then((r) => { S.recCache = { key, data: r }; if (slot.isConnected) draw(r); }).catch(() => slot.replaceChildren());
  }
  return slot;
}

// Chat block from the recommend_for_cart tool.
function recsBlock(b) {
  return h("div", { class: "stack recs-block" },
    essentialsStrip(b.essentials),
    b.bundle ? bundleCard(b.bundle.anchor, b.bundle.items, b.bundle.title, { anchorInCart: true, negotiate: true }) : null,
    (b.items || []).length ? carousel(b.items) : null);
}

// Product drawer: frequently bought together + similar items.
async function productRecs(p, slot) {
  try {
    const r = await call(`/api/recs/product/${p.sku}`);
    slot.replaceChildren(...[
      r.together.length ? bundleCard(p, r.together.slice(0, 2), "Frequently bought together") : null,
      r.together.length > 2 ? h("div", {}, h("h4", { style: "margin:6px 0" }, "Customers who bought this also bought"), carousel(r.together.slice(2))) : null,
      r.similar.length ? h("div", {}, h("h4", { style: "margin:6px 0" }, "Similar items"), carousel(r.similar)) : null].filter(Boolean));
    return true;
  } catch (_) { return false; }
}

// Home: Shopper DNA + your next buy.
function nextBuyShelf() {
  const root = h("section", { class: "row-block shelf nextbuy" });
  Promise.all([call("/api/recs/next"), call("/api/recs/dna")]).then(([nb, dna]) => {
    if (!root.isConnected || !nb.items.length) return;
    const traits = dna.traits || [];
    root.replaceChildren(
      h("div", { class: "shelf-head" }, h("h2", {}, nb.after ? "Your next buy" : "Popular right now"),
        h("span", { class: "small muted grow" }, nb.after ? `Predicted from your recent orders (${nb.after.toLowerCase()}) by the bought-together, buy-next and taste models` : "Order something and this row learns your taste")),
      h("div", { class: "nb-grid" },
        traits.length ? h("div", { class: "dna" },
          h("div", { class: "dna-head" }, h("b", {}, "Your shopper DNA"), h("span", { class: "tiny muted" }, `from ${dna.based_on} items · BPR taste factors`)),
          traits.map((t) => h("div", { class: "dna-row" }, h("span", { class: "dna-em" }, t.emoji), h("span", { class: "grow small" }, t.label),
            h("span", { class: "dna-track" }, h("span", { style: `width:${Math.round(t.share * 100)}%` })), h("b", { class: "small" }, `${Math.round(t.share * 100)}%`))),
          dna.tier !== null ? h("div", { class: "tiny muted" }, `${dna.tier_label}: you usually buy around the ${ordinal(Math.round(dna.tier * 100))} percentile of prices.`) : null,
          (nb.kinds || []).length ? h("div", { class: "nb-kinds" }, h("span", { class: "tiny muted" }, `After ${nb.last_label || "your last order"}, likely next:`),
            nb.kinds.map((k) => h("a", { class: "tagchip", href: `#/search?sub=${k.kind}` }, `${k.label} ${Math.round(k.p * 100)}%`))) : null) : null,
        h("div", { class: "nb-items" }, carousel(nb.items))));
  }).catch(() => root.remove());
  return root;
}
