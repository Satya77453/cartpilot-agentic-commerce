/* CartPilot shopper UI.
   Commerce surfaces (Amazon / Flipkart patterns): header search, category bar, product cards, cart drawer,
   product details, orders with a delivery stepper, Subscribe & Save, price-details box.
   Agent surfaces (ChatGPT patterns): sidebar with chats, composer with a tool picker, connectors you can switch
   off, and a collapsible "activity" log of every agent hand-off, tool call and guardrail.
   Every purchase goes through the Trusted Surface approval sheet - the AI cannot approve it. */
"use strict";

const $ = (id) => document.getElementById(id);
const S = {
  profile: null, persona: null, store: null, connectors: null, disabled: new Set(),
  chats: [], chatId: null, busy: false, cart: null, metrics: null, compare: [], subInfo: {}, lastRoute: null,
  suggestions: [], focus: null,   // focus = product the shopper attached to the next question
  liveMode: false, wish: [], openTimelines: new Set(), ordersTab: "all", orderStatus: null,
};

const STARTERS = {
  cust_priya: [
    ["👟", "Waterproof running shoes in UK size 7 under ₹4,000, delivered within 3 days"],
    ["💪", "Vegan chocolate protein powder, at least 1 kg, rated 4 stars or more, under ₹3,000"],
    ["🧥", "Why is my rain jacket delayed?"],
    ["🍵", "Set up a monthly refill of the green tea I bought"],
  ],
  cust_arjun: [
    ["🎧", "Noise-cancelling over-ear headphones with at least 30 hours battery under ₹10,000, not Sonique"],
    ["🍟", "Buy an air fryer of 4 litres or more under ₹7,000 delivered by tomorrow"],
    ["⌚", "Smartwatch with GPS and an AMOLED display under ₹12,000, rating 4.2 or higher"],
    ["↩️", "I'd like to return the Wavecrest headphones, the sound is muffled"],
  ],
  cust_meera: [
    ["👶", "Get me 2 packs of size M hypoallergenic diapers, total budget ₹1,800"],
    ["💧", "A BPA-free stainless steel water bottle, 1 litre, in blue, below ₹900"],
    ["📦", "My air fryer arrived damaged"],
    ["🔮", "Am I running low on anything?"],
  ],
};

// "+" menu in the composer: like ChatGPT's tool picker. send=false pre-fills the box for the shopper to finish.
const TOOLS = [
  { icon: "🔎", label: "Find a product", hint: "Search with budget, size, rating, delivery", text: "I need ", send: false, conn: "catalog" },
  { icon: "📦", label: "Track my orders", hint: "Live status, ETA and delays", text: "When will my orders arrive?", send: true, conn: "orders" },
  { icon: "↩️", label: "Return or report a problem", hint: "Returns, damaged or missing items", text: "I'd like to return ", send: false, conn: "orders" },
  { icon: "🔮", label: "Am I running low?", hint: "Predicts when essentials run out", text: "Am I running low on anything?", send: true, conn: "subscriptions" },
  { icon: "🤝", label: "Negotiate my cart", hint: "Agent-to-agent price negotiation", text: "Negotiate a better price for my cart", send: true, conn: "negotiation" },
  { icon: "💳", label: "Check out my cart", hint: "Agent prepares, you approve", text: "Checkout my cart", send: true, conn: "payments" },
  { icon: "📊", label: "My spending this month", hint: "Spend by category", text: "How much did I spend this month?", send: true, conn: "insights" },
];

const CAT_OF = {};      // subcategory -> category (filled from /api/storefront)
const SUB_LABEL = {};   // subcategory -> label
const tint = (sub) => "t-" + (CAT_OF[sub] || "other");
const pct = (p) => (p.mrp > p.price ? Math.round(100 * (1 - p.price / p.mrp)) : 0);
const first = (name) => String(name || "").split(" ")[0];
const avClass = (id) => "av-" + (Math.abs([...String(id)].reduce((a, c) => a + c.charCodeAt(0), 0)) % 4);

// Real product photos (DummyJSON CDN / Amazon image CDN). Falls back to the category emoji if a photo can't load.
function pimage(p, cls = "") {
  const srcs = [p.image, ...((p.images || []).slice(1))].filter(Boolean);
  const fallback = () => studioArt(p) || h("span", { class: "pimg-ph" }, icoFor(p.subcategory || p.sub, 34));
  if (!srcs.length) return fallback();
  const img = h("img", { src: srcs[0], alt: p.name || "", loading: "lazy", decoding: "async", referrerpolicy: "no-referrer", class: cls });
  let i = 0;
  img.addEventListener("error", () => { i += 1; if (i < srcs.length) img.src = srcs[i]; else img.replaceWith(fallback()); });
  return img;
}
function remember(p) { if (p && p.sku) S.subInfo[p.sku] = Object.assign(S.subInfo[p.sku] || {}, { sub: p.subcategory, image: p.image, emoji: p.emoji, name: p.name, price: p.price }); }
function thumb(sku, emoji, extra = "") {
  const info = S.subInfo[sku] || {};
  return h("div", { class: "thumb " + extra + " " + tint(info.sub || subOfSku(sku)) }, pimage({ image: info.image, emoji: emoji || info.emoji, name: info.name, subcategory: info.sub || subOfSku(sku) }));
}

// Quantity steppers stay in sync with the cart everywhere they are shown (cards, product page, chat).
const QTY_SLOTS = new Set();
function cartQty(sku) { const it = S.cart && (S.cart.items || []).find((x) => x.sku === sku); return it ? it.qty : 0; }
function qtySlot(p, big) {
  const el = h("div", { class: "qty-slot" + (big ? " big" : ""), "data-sku": p.sku });
  el._born = Date.now();
  el._render = () => {
    const n = cartQty(p.sku);
    if (!p.in_stock && !n) { el.replaceChildren(h("button", { class: "btn cart", disabled: true }, "Out of stock")); return; }
    if (!n) { el.replaceChildren(h("button", { class: "btn cart add-btn", onclick: (e) => addToCart(p.sku, p.name, e.currentTarget) }, ico("cart", 16), "Add to cart")); return; }
    el.replaceChildren(h("div", { class: "qstep", role: "group", "aria-label": `${n} in cart` },
      h("button", { type: "button", onclick: (e) => setQty(p.sku, n - 1, e.currentTarget), "aria-label": n === 1 ? "Remove from cart" : "One less", title: n === 1 ? "Remove" : "One less" }, ico(n === 1 ? "trash" : "minus", 16)),
      h("span", { class: "n" }, h("b", {}, n), h("small", {}, " in cart")),
      h("button", { type: "button", onclick: (e) => setQty(p.sku, n + 1, e.currentTarget), "aria-label": "One more", title: "One more" }, ico("plus", 16))));
  };
  el._render();
  QTY_SLOTS.add(el);
  return el;
}
function refreshQtySlots() {
  for (const el of QTY_SLOTS) {
    if (!el.isConnected) { if (Date.now() - el._born > 4000) QTY_SLOTS.delete(el); continue; }
    el._render();
  }
}
function flyToCart(fromEl, label) {
  const cart = $("cart-btn");
  if (!cart) return;
  cart.classList.remove("bump"); void cart.offsetWidth; cart.classList.add("bump");
  if (!fromEl || !fromEl.getBoundingClientRect) return;
  const a = fromEl.getBoundingClientRect(), b = cart.getBoundingClientRect();
  const fly = h("span", { class: "fly" + (label.startsWith("−") ? " minus" : "") }, label);
  fly.style.left = `${a.left + a.width / 2}px`; fly.style.top = `${a.top}px`;
  document.body.append(fly);
  requestAnimationFrame(() => { fly.style.transform = `translate(${b.left + b.width / 2 - a.left - a.width / 2}px, ${b.top - a.top}px) scale(.7)`; fly.style.opacity = ".2"; });
  setTimeout(() => fly.remove(), 800);
}

// Wishlist (this browser only)
function inWish(sku) { return S.wish.some((x) => x.sku === sku); }
function toggleWish(p, btn) {
  if (inWish(p.sku)) { S.wish = S.wish.filter((x) => x.sku !== p.sku); toast("Removed from your wishlist", "info", 1800); }
  else { S.wish.unshift({ sku: p.sku, name: p.name, price: p.price, mrp: p.mrp, image: p.image, emoji: p.emoji, rating: p.rating, reviews: p.reviews, brand: p.brand, subcategory: p.subcategory, in_stock: p.in_stock, delivery_eta: p.delivery_eta }); toast("♥ Saved to your wishlist", "ok", 1800); }
  local.set("wish", S.wish.slice(0, 60));
  if (btn) btn.classList.toggle("on", inWish(p.sku));
}
function wishBtn(p) {
  return h("button", { class: "wish" + (inWish(p.sku) ? " on" : ""), title: "Save to wishlist", "aria-label": "Save to wishlist",
    onclick: (e) => { e.stopPropagation(); toggleWish(p, e.currentTarget); } }, ico("heart", 18));
}

function starterList() {
  if (S.suggestions && S.suggestions.length) return S.suggestions.slice(0, 4).map((x) => [x.icon, x.label, x.prompt]);
  return (STARTERS[S.profile.id] || []).map(([i, t]) => [i, t, t]);
}

// Chips follow the screen and the conversation: refreshed on every page/drawer change and after every answer.
let _sugT = 0, _sugKey = "";
async function refreshSuggestions(force) {
  const page = pageContext();
  const key = JSON.stringify(page) + "|" + (S.chatId || "") + "|" + ((currentChat() || { turns: [] }).turns.length);
  if (!force && key === _sugKey) return;
  _sugKey = key;
  try {
    S.suggestions = (await call("/api/suggestions", { method: "POST", body: { page, session_id: S.chatId } })).suggestions || [];
    if (window.Pilot && Pilot.renderCtx) Pilot.renderCtx();
  } catch (_) {}
}
function suggestSoon() { clearTimeout(_sugT); _sugT = setTimeout(() => refreshSuggestions(), 250); }
setInterval(() => { if (S.profile && !S.busy && !document.hidden) refreshSuggestions(); }, 1000);

// ================================================================== storage (per shopper, this browser only)
const local = {
  key: (k) => `cp2_${k}_${S.persona}`,
  get(k, d) { try { const v = JSON.parse(localStorage.getItem(this.key(k))); return v === null ? d : v; } catch (_) { return d; } },
  set(k, v) { try { localStorage.setItem(this.key(k), JSON.stringify(v)); } catch (_) { /* storage full: keep going */ } },
};

async function call(path, opts) {
  try { return await api(path, opts); } catch (e) {
    if (e.status === 401) { signOut(); throw new Error("Your session expired - please choose a shopper again."); }
    throw e;
  }
}

// ================================================================== sign in
const STYLE_CARDS = [
  ["gadgets", "headphones", "Gadget lover", "Phones, audio, wearables"], ["home", "pot", "Home maker", "Kitchen & home essentials"],
  ["fashion", "shirt", "Style seeker", "Clothes, shoes, accessories"], ["fitness", "dumbbell", "Fitness first", "Gear, protein, trackers"],
  ["family", "basket", "Budget family", "Groceries, toys, value packs"]];

async function showSignin(tab) {
  $("shell").hidden = true;
  $("signin").hidden = false;
  if (window.Pilot && Pilot.root) { Pilot.root.remove(); Pilot.root = null; }
  const data = await api("/api/personas");
  const shoppers = data.personas.filter((p) => p.role === "shopper");
  const builtIn = shoppers.filter((p) => !p.created), mine = shoppers.filter((p) => p.created);
  const card = (p) => h("button", { class: "persona", onclick: () => signIn(p.id) },
    h("span", { class: "avatar " + avClass(p.id) }, p.avatar),
    h("span", { class: "p-body" },
      h("b", {}, p.name, p.created ? h("span", { class: "tagchip new" }, "Your shopper") : null),
      h("span", { class: "small muted" }, [p.city, p.tier ? p.tier[0].toUpperCase() + p.tier.slice(1) + " member" : null].filter(Boolean).join(" · ")),
      h("span", { class: "small" }, p.persona)),
    h("span", { class: "go" }, "Continue", ico("chevronRight", 16)));
  const list = h("div", { class: "persona-list" }, builtIn.map(card),
    mine.length ? h("div", { class: "pl-kicker", style: "margin:10px 0 2px" }, "Shoppers you created") : null, mine.map(card));
  const tabs = h("div", { class: "signin-tabs", role: "tablist" });
  const pane = h("div", {});
  const show = (t) => {
    tabs.replaceChildren(
      h("button", { class: t === "pick" ? "on" : "", onclick: () => show("pick") }, ico("users", 16), "Choose a demo shopper"),
      h("button", { class: t === "create" ? "on" : "", onclick: () => show("create") }, ico("plus", 16), "Create your own"));
    pane.replaceChildren(t === "pick"
      ? h("div", {}, h("p", { class: "muted" }, "Each shopper has their own orders, subscriptions and spending rules."), list)
      : signupForm());
  };
  show(tab || "pick");
  $("persona-list").replaceWith(h("div", { id: "persona-list" }, tabs, pane));
  const head = document.querySelector(".signin-panel > h2");
  if (head) head.remove();
  const sub = document.querySelector(".signin-panel > p.muted");
  if (sub) sub.remove();
}

function signupForm() {
  const f = { style: "gadgets", budget: "50000" };
  const field = (label, input, hint) => h("label", { class: "fld" }, h("span", {}, label), input, hint ? h("small", { class: "muted" }, hint) : null);
  const name = h("input", { name: "name", required: true, maxlength: "60", placeholder: "e.g. Kavya Rao", autocomplete: "name" });
  const email = h("input", { name: "email", type: "email", maxlength: "80", placeholder: "kavya@example.com (optional)", autocomplete: "email" });
  const phone = h("input", { name: "phone", required: true, inputmode: "numeric", maxlength: "14", placeholder: "10-digit mobile", autocomplete: "tel" });
  const line1 = h("input", { name: "line1", required: true, maxlength: "120", placeholder: "Flat / house no., street, area", autocomplete: "street-address" });
  const pin = h("input", { name: "pincode", required: true, inputmode: "numeric", maxlength: "6", placeholder: "6-digit PIN", autocomplete: "postal-code" });
  const city = h("input", { name: "city", required: true, maxlength: "40", placeholder: "City", autocomplete: "address-level2" });
  const state = h("select", { name: "state" }, h("option", { value: "" }, "State"), STATES.map((x) => h("option", { value: x }, x)));
  const brands = h("input", { name: "favorite_brands", maxlength: "120", placeholder: "e.g. Nike, boAt, Prestige (optional)" });
  pin.addEventListener("input", () => {
    const hint = PIN_HINT[pin.value.slice(0, 3)];
    if (hint && pin.value.length >= 3) { if (!city.value) city.value = hint[0]; if (!state.value) state.value = hint[1]; }
  });
  const styles = h("div", { class: "style-grid" });
  const drawStyles = () => styles.replaceChildren(...STYLE_CARDS.map(([id, icon, label, hint]) =>
    h("button", { type: "button", class: "style-card" + (f.style === id ? " on" : ""), onclick: () => { f.style = id; drawStyles(); } },
      ico(icon, 20), h("b", {}, label), h("small", {}, hint))));
  drawStyles();
  const budget = h("div", { class: "seg-row" });
  const drawBudget = () => budget.replaceChildren(...[["10000", "₹10k"], ["25000", "₹25k"], ["50000", "₹50k"], ["100000", "₹1L"], ["250000", "₹2.5L"]].map(([v, l]) =>
    h("button", { type: "button", class: f.budget === v ? "on" : "", onclick: () => { f.budget = v; drawBudget(); } }, l)));
  drawBudget();
  const err = h("div", { class: "err small", hidden: true });
  const go = h("button", { class: "btn primary big", type: "submit" }, "Create shopper & start shopping", ico("chevronRight", 16));
  const form = h("form", { class: "signup", autocomplete: "on" },
    h("p", { class: "muted" }, "Make a shopper that feels like you. It gets a demo card and UPI (nothing is charged), spending limits from your budget, and an empty order history."),
    h("div", { class: "fgrid" }, field("Full name", name), field("Mobile", phone), field("Email", email), field("PIN code", pin),
      h("div", { class: "span2" }, field("Address", line1)), field("City", city), field("State", state)),
    h("div", { class: "fld" }, h("span", {}, "Shopping style"), styles),
    h("div", { class: "fld" }, h("span", {}, "Monthly shopping budget"), budget,
      h("small", { class: "muted" }, "Sets your agent's guardrails: per-order limit, monthly cap and when a passcode is needed.")),
    field("Favourite brands", brands), err, go);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    go.disabled = true;
    try {
      const res = await api("/api/signup", { method: "POST", body: { name: name.value, email: email.value, phone: phone.value, line1: line1.value,
        pincode: pin.value, city: city.value, state: state.value, style: f.style, monthly_budget: f.budget, favorite_brands: brands.value } });
      CP.setToken(res.token);
      toast(`Welcome, ${first(res.profile.name)}! Your demo shopper is ready.`, "ok", 3500);
      await enter(res.profile);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; } finally { go.disabled = false; }
  });
  return form;
}

async function signIn(personaId) {
  const res = await api("/api/login", { method: "POST", body: { persona: personaId } });
  CP.setToken(res.token);
  await enter(res.profile);
}

function signOut() {
  stopSync();
  CP.setToken("");
  S.profile = null;
  Live.latest = null; S.compare = []; S.focus = null; S.cart = null; S.subInfo = {};
  $("compare-tray").hidden = true;
  closeOverlays();
  showSignin();
}

async function enter(profile) {
  S.profile = profile;
  S.persona = profile.id;
  S.disabled = new Set(local.get("disabled", []));
  S.chats = local.get("chats", []);
  S.wish = local.get("wish", []);
  S.liveMode = !!local.get("live", false);
  S.chatId = null;
  $("signin").hidden = true;
  $("shell").hidden = false;
  $("hello").textContent = "Hi, " + first(profile.name);
  const av = $("nav-avatar");
  if (av) { av.textContent = profile.avatar; av.className = "avatar sm " + avClass(profile.id); }
  renderDeliverTo();
  renderAccountMenu();
  const [store, conns, sugg] = await Promise.all([call("/api/storefront"), call("/api/connectors"), call("/api/suggestions")]);
  S.store = store;
  $("search-input").placeholder = "Search " + store.product_count.toLocaleString("en-IN") + " products";
  S.connectors = conns;
  S.suggestions = sugg.suggestions || [];
  for (const c of store.categories) for (const s of c.subcategories) { CAT_OF[s.id] = c.id; SUB_LABEL[s.id] = s.label; }
  renderCatbar();
  renderSearchCats();
  renderConnCount();
  renderChatList();
  await refreshCart();
  refreshMetrics();
  refreshNotifications();
  Pilot.init();
  Live.syncToggle();
  S.lastRoute = null;
  route();
  startSync();
}

// ================================================================== routing
function nav(hash) {
  if (location.hash !== hash) history.pushState(null, "", hash);
  route();
}

function route() {
  if (!S.profile) return;
  const hash = location.hash || "#/home";
  if (hash === S.lastRoute) return;
  S.lastRoute = hash;
  suggestSoon();
  const [path, query] = hash.slice(1).split("?");
  const parts = path.split("/").filter(Boolean);
  const params = new URLSearchParams(query || "");
  closeOverlays();
  renderCompareTray();
  document.querySelectorAll("#catbar .dept").forEach((d) => { if (d.contains(document.activeElement)) { d.classList.add("shut"); document.activeElement.blur(); } });
  document.querySelectorAll(".side-nav a").forEach((a) => a.classList.toggle("active", a.dataset.nav === (parts[0] || "home")));
  if (window.innerWidth <= 960) $("shell").classList.remove("side-open");
  const main = $("main");
  main.scrollTop = 0;
  window.scrollTo(0, 0);
  if (parts[0] === "chat" && window.Pilot && Pilot.openState) Pilot.hide();
  if (parts[0] !== "chat" && window.Pilot && Pilot.openState) Pilot.attach();
  document.querySelectorAll("#catbar [data-tab]").forEach((a) => a.classList.toggle("on", a.dataset.tab === (parts[0] === "search" ? (params.get("row") || params.get("cat") || "") : parts[0] || "home")));
  switch (parts[0]) {
    case "chat": return showChat(parts[1] || null);
    case "search": return showSearch(params);
    case "compare": return showCompare();
    case "offers": return showOffers();
    case "orders": return showOrders();
    case "subscriptions": return showSubscriptions();
    case "controls": return showControls();
    case "connectors": return showConnectors();
    case "account": return showAccount();
    case "addresses": return showAddresses();
    case "memory": return showMemory();
    case "wishlist": return showWishlist();
    default: return showHome();
  }
}

// ================================================================== header pieces
function renderCatbar() {
  const bar = $("catbar");
  const depts = S.store.departments || S.store.categories.map((c) => ({ id: c.id, label: c.label, count: c.subcategories.reduce((n, x) => n + x.count, 0), subcategories: c.subcategories }));
  const tab = (id, href, icon, label, cls = "") => h("a", { href, "data-tab": id, class: "tab " + cls }, ico(icon, 16), label);
  const mega = (d) => {
    const subs = (S.store.categories.find((c) => c.id === d.id) || { subcategories: [] }).subcategories;
    return h("div", { class: "mega" },
      h("div", { class: "mega-head" }, h("b", {}, d.label), h("span", { class: "muted small" }, `${d.count.toLocaleString("en-IN")} products`),
        h("a", { href: `#/search?cat=${d.id}`, class: "small" }, "View all ›")),
      h("div", { class: "mega-grid" }, subs.map((x) => h("a", { href: `#/search?sub=${x.id}`, class: "mega-item" },
        h("span", { class: "mega-img" }, pimage({ image: x.image, name: x.label, subcategory: x.id })),
        h("span", { class: "grow" }, h("b", {}, x.label), h("small", {}, `${x.count} product${x.count === 1 ? "" : "s"}${x.from_price ? " · from " + inr(x.from_price) : ""}`))))));
  };
  bar.replaceChildren(
    tab("home", "#/home", "home", "For you"),
    tab("offers", "#/offers", "tag", "Offers", "hot"),
    tab("sale", "#/search?row=sale", "percent", "Mega sale", "sale"),
    tab("trending", "#/search?row=trending", "trend", "Trending"),
    tab("budget", "#/search?row=budget", "gift", "Under ₹999"),
    h("span", { class: "catbar-sep" }),
    ...depts.map((d) => h("div", { class: "dept", onmouseleave: (e) => e.currentTarget.classList.remove("shut") },
      h("a", { href: `#/search?cat=${d.id}`, "data-tab": d.id, class: "tab" }, d.label, h("span", { class: "cnt" }, d.count)), mega(d))));
}

function renderSearchCats() {
  const sel = $("search-cat");
  sel.replaceChildren(h("option", { value: "" }, "All"),
    ...S.store.categories.map((c) => h("optgroup", { label: c.label },
      c.subcategories.map((s) => h("option", { value: s.id }, `${s.label} (${s.count})`)))));
}

function renderAccountMenu() {
  const p = S.profile;
  $("account-menu").replaceChildren(
    h("div", { class: "menu-head row" }, h("span", { class: "avatar sm " + avClass(p.id) }, p.avatar),
      h("div", { class: "grow" }, h("b", {}, p.name), h("div", { class: "small muted" },
        `${(p.loyalty_tier || "").toUpperCase()} member · KYC ${p.kyc_verified ? "verified ✓" : "not verified"}`))),
    h("a", { href: "#/account" }, ico("user", 16), "Your account"),
    h("a", { href: "#/orders" }, ico("box", 16), "Your orders"),
    h("a", { href: "#/addresses" }, ico("pin", 16), "Your addresses"),
    h("a", { href: "#/wishlist" }, ico("heart", 16), "Your wishlist"),
    h("a", { href: "#/subscriptions" }, ico("refresh", 16), "Subscribe & Save"),
    h("a", { href: "#/controls" }, ico("shield", 16), "Spending controls"),
    h("a", { href: "#/connectors" }, ico("plug", 16), "Connectors"),
    h("a", { href: "/admin" }, ico("sliders", 16), "Operations console"),
    h("a", { href: "/classic" }, ico("grid", 16), "Classic UI"),
    h("button", { onclick: signOut }, ico("logout", 16), "Switch shopper"));
}

function renderConnCount() {
  const total = S.connectors ? S.connectors.connectors.length : 0;
  const on = total - S.disabled.size;
  $("conn-count").textContent = `${on}/${total} on`;
}

// ================================================================== product card (shared)
function productCard(p, opts = {}) {
  const off = pct(p);
  remember(p);
  const verified = opts.compliance && (p.compliance || []).length && p.compliance.every((c) => c.ok);
  const open = () => openProduct(p.sku);
  const card = h("div", { class: "pcard", "data-sku": p.sku },
    h("button", { class: "pimg " + tint(p.subcategory) + (p.image ? " photo" : ""), onclick: open, "aria-label": "View " + p.name }, pimage(p),
      off >= 5 ? h("span", { class: "deal" }, `-${off}%`) : null,
      verified ? h("span", { class: "verified", title: "Meets every requirement you gave the agent" }, "✓ Agent-verified") : null),
    wishBtn(p),
    opts.comparable ? compareToggle(p) : null,
    h("div", { class: "pbody" },
      h("button", { class: "ptitle", onclick: open }, p.name),
      h("div", { class: "pbrand" }, p.brand),
      p.why ? h("div",{class:"rec-why"},p.why) : null,
      p.signals && window.signalBar ? signalBar(p.signals) : null,
      opts.compliance ? h("div", { class: "row" }, ratingRow(p), h("button", { class: "btn link small", onclick: () => ask(`summarize reviews for ${p.sku}`) }, "Reviews")) : ratingRow(p),
      h("div", { class: "price-row" }, h("span", { class: "price" }, h("small", {}, "₹"), Math.round(p.price).toLocaleString("en-IN")),
        off ? h("span", { class: "mrp" }, inr(p.mrp)) : null, off ? h("span", { class: "off" }, `${off}% off`) : null),
      deliveryLine(p),
      opts.compliance && p.estimate ? h("div",{class:"rec-why"},inr(p.estimate.total)+" estimated delivered"+(p.estimate.code?" · "+p.estimate.code:"")) : null,
      opts.compliance && p.reason ? h("div", { class: "reason" }, "💡 " + p.reason) : null,
      opts.misses && (p.misses || []).length ? h("div", { class: "misses" }, p.misses.map((m) => h("span", {}, "✗ " + m))) : null,
      opts.compliance && (p.compliance || []).length ? h("div", { class: "checks" }, p.compliance.map((c) =>
        h("span", { class: "check" + (c.ok ? "" : " no"), title: c.detail }, (c.ok ? "✓ " : "✗ ") + c.label))) : null,
      h("div", { class: "pactions" }, qtySlot(p),
        h("button", { class: "btn buy", onclick: () => buyNow(p), disabled: !p.in_stock }, "Buy now"))));
  return card;
}

function ratingRow(p) {
  const cls = p.rating >= 4 ? "" : p.rating >= 3 ? " mid" : " low";
  return h("div", { class: "row small" }, h("span", { class: "rbadge" + cls }, `${p.rating} ★`),
    h("span", { class: "muted" }, `(${Number(p.reviews || 0).toLocaleString("en-IN")})`));
}

function deliveryLine(p) {
  if (!p.in_stock) return h("div", { class: "deliv bad" }, "Currently unavailable");
  const fast = p.delivery_days !== undefined && p.delivery_days <= 1;
  return h("div", { class: "deliv" + (fast ? " fast" : "") }, "Delivery by ", h("b", {}, fmtDate(p.delivery_eta)));
}

function compareToggle(p) {
  const on = S.compare.some((x) => x.sku === p.sku);
  const box = h("input", { type: "checkbox", checked: on, "data-cmp": p.sku });
  box.addEventListener("change", () => toggleCompare(p, box.checked));
  return h("label", { class: "cmp", title: "Add to compare" }, box, "Compare");
}

function carousel(items, opts = {}) {
  const track = h("div", { class: "carousel-track" }, items.map((p) => productCard(p, opts)));
  const step = (d) => track.scrollBy({ left: d * (track.clientWidth - 80), behavior: "smooth" });
  return h("div", { class: "carousel" + (opts.compliance ? " chat-carousel" : "") },
    items.length > 3 ? h("button", { class: "nav l", onclick: () => step(-1), "aria-label": "Scroll left" }, "‹") : null,
    track,
    items.length > 3 ? h("button", { class: "nav r", onclick: () => step(1), "aria-label": "Scroll right" }, "›") : null);
}

// ================================================================== home
function bannerCarousel(banners) {
  if (!banners || !banners.length) return null;
  let i = 0;
  const slides = banners.map((b, k) => h("a", { class: "banner b" + (k % 4), href: `#/search?sub=${b.sub}`, "aria-label": b.title },
    h("div", { class: "b-copy" }, h("span", { class: "b-kicker" }, ico("spark", 14), "Featured collection"), h("h2", {}, b.title),
      h("p", {}, b.line), h("span", { class: "b-cta" }, `From ${inr(b.from_price)} ›`)),
    h("div", { class: "b-imgs" }, b.images.map((src, j) => h("div", { class: "b-img i" + j }, pimage({ image: src, name: b.title, subcategory: b.sub }))))));
  const track = h("div", { class: "banner-track" }, slides);
  const dots = h("div", { class: "banner-dots" }, banners.map((_, k) => h("button", { class: k ? "" : "on", "aria-label": `Slide ${k + 1}`, onclick: () => go(k) })));
  const go = (k) => {
    i = (k + banners.length) % banners.length;
    track.style.transform = `translateX(-${i * 100}%)`;
    [...dots.children].forEach((d, n) => d.classList.toggle("on", n === i));
  };
  const wrap = h("section", { class: "banners" }, track,
    h("button", { class: "bnav l", onclick: () => go(i - 1), "aria-label": "Previous" }, "‹"),
    h("button", { class: "bnav r", onclick: () => go(i + 1), "aria-label": "Next" }, "›"), dots);
  const timer = setInterval(() => { if (!wrap.isConnected) { clearInterval(timer); return; } if (!wrap.matches(":hover")) go(i + 1); }, 6000);
  return wrap;
}

function countdown(el) {
  const tick = () => {
    if (!el.isConnected) return clearInterval(t);
    const now = new Date(), end = new Date(now); end.setHours(23, 59, 59, 999);
    const sec = Math.max(0, Math.floor((end - now) / 1000));
    el.textContent = [Math.floor(sec / 3600), Math.floor(sec / 60) % 60, sec % 60].map((x) => String(x).padStart(2, "0")).join(" : ");
  };
  const t = setInterval(tick, 1000);
  queueMicrotask(tick);
  return el;
}

function offerCard(o, i) {
  return h("div", { class: "offer o" + (i % 4) },
    h("div", { class: "offer-top" }, ico("tag", 18), h("span", { class: "code" }, o.code)),
    h("p", {}, o.label),
    h("button", { class: "btn link small", onclick: () => { navigator.clipboard && navigator.clipboard.writeText(o.code).catch(() => {}); toast(`Code ${o.code} copied. The agent applies the best code at checkout automatically.`, "ok", 3000); } }, "Copy code"));
}

function shoppingBrief(subs) {
  const category = h("select", {}, subs.map(s => h("option", {value:s.label}, s.label)));
  const budget = h("input", {type:"number", min:1, max:10000000, required:true, value:"4000"});
  const rating = h("select", {}, ["Any", "3.5", "4", "4.5"].map(v => h("option", {value:v}, v === "Any" ? v : v + " ★")));
  const days = h("select", {}, ["Any", "1", "2", "3", "5", "7"].map(v => h("option", {value:v}, v === "Any" ? v : v + (v === "1" ? " day" : " days"))));
  const prompt = () => "Find " + category.value + " under ₹" + budget.value +
    (rating.value === "Any" ? "" : ", rated " + rating.value + " stars or more") +
    (days.value === "Any" ? "" : ", delivered within " + days.value + " days");
  const preview = h("output", {"aria-live":"polite"}, prompt());
  return h("form", {class:"brief", oninput:() => preview.textContent = prompt(),
    onsubmit:e => { e.preventDefault(); ask(prompt()); }},
    h("h2", {}, ico("spark",19), "Build a shortlist"),
    h("label", {}, "Category", category),
    h("label", {}, "Budget (₹)", budget),
    h("div", {class:"brief-pair"}, h("label", {}, "Min. rating", rating), h("label", {}, "Delivery", days)),
    preview, h("button", {type:"submit"}, "Find matches", ico("chevronRight",16)));
}

function showHome() {
  const p = S.profile;
  const g = p.guardrails || {};
  const low = (S.store.runout || []).filter((r) => r.running_low);
  const starters = starterList();
  const heroComposer = composer({ big: true });
  const subs = S.store.categories.flatMap((c) => c.subcategories);
  const top = [...subs].sort((a,b)=>Number(ART_KEYS.includes(b.id))-Number(ART_KEYS.includes(a.id)) || b.count-a.count).slice(0,14);
  const sale = (S.store.rows.find((r) => r.id === "sale") || S.store.rows.find((r) => r.id === "deals") || { items: [] }).items;
  const page = h("div", { class: "page home" },
    featureShelf(S.store.featured), discoveryShelf(), nextBuyShelf(),
    h("div", { class: "quick-cats" }, top.map((s) => h("a", { class: "qc", href: `#/search?sub=${s.id}` },
      h("span", { class: "qc-img" }, pimage({ image: s.image, name: s.label, subcategory: s.id })),
      h("span", { class: "qc-l" }, s.label), h("span", { class: "qc-n" }, `${s.count} items`)))),
    h("div", { class: "home-top" + (S.store.banners?.length ? "" : " no-banner") },
      bannerCarousel(S.store.banners),
      h("aside", { class: "dotd" },
        h("div", { class: "dotd-head" }, ico("flame", 18), h("b", {}, "Deals of the day"), h("span", { class: "grow" }), h("span", { class: "dotd-timer" }, "ends in ", countdown(h("b", {})))),
        h("div", { class: "dotd-list" }, sale.slice(0, 3).map((x) => h("button", { class: "dotd-item", onclick: () => openProduct(x.sku) },
          h("span", { class: "dotd-img" }, pimage(x)), h("span", { class: "grow" }, h("b", {}, x.name), h("span", { class: "price-row" },
            h("span", { class: "price" }, inr(x.price)), x.mrp > x.price ? h("span", { class: "off" }, `${pct(x)}% off`) : null))))),
        h("a", { class: "btn sm ghost", href: "#/search?row=sale" }, "See the mega sale", ico("chevronRight", 14)))),
    h("div", {class:"launchpad",id:"shopping-desk"}, h("section", { class: "hero agent-hero" },
      h("div", { class: "agent-hero-copy" },
        h("span", { class: "eyebrow" }, ico("spark", 14), S.store.model_label),
        h("h1", {}, `What are we shopping for, ${first(p.name)}?`),
        h("p", { class: "sub" }, "Tell me what matters. I’ll check the catalogue, compare options and negotiate a price. You approve the order.")),
      heroComposer,
      h("div", { class: "starters" }, starters.map(([icon, label, prompt]) =>
        h("button", { class: "starter", onclick: () => ask(prompt), title: prompt }, h("span", { class: "ico" }, icon), label))),
      h("div", { class: "hero-actions" },
        h("button", { class: "btn live-cta", onclick: () => Live.enable(true) }, ico("eye", 16), "Watch the agent shop for me"),
        h("button", { class: "btn ghost", onclick: () => Pilot.show() }, ico("chat", 16), "Open the assistant")),
      h("div", { class: "trust-strip" },
        h("span", {}, ico("plug", 14), h("a", { href: "#/connectors" }, `${S.connectors.connectors.length - S.disabled.size} connectors on`)),
        h("span", {}, ico("shield", 14), `Limit ${inr(g.per_order_limit)} per order · passcode above ${inr(g.step_up_threshold)}`),
        h("span", {}, ico("shieldCheck", 14), "Payments need your signed approval"),
        h("span", {}, ico("mic", 14), "Voice input in Chrome & Edge"))), shoppingBrief(subs)),
    (S.store.offers || []).length ? h("section", { class: "row-block offers-strip" },
      h("div", { class: "shelf-head" }, h("h2", {}, "Offers for you"), h("a", { class: "small", href: "#/offers" }, "All offers ›")),
      h("div", { class: "offers" }, S.store.offers.slice(0, 4).map(offerCard))) : null,
    low.length ? h("div", { class: "row-block" }, ...low.map((r) => h("div", { class: "alert" }, h("span", { class: "big" }, ico("refresh", 22)),
      h("div", { class: "grow" }, h("b", {}, `${r.name} runs out in about ${r.days_left} days`),
        h("span", { class: "small muted" }, `Last ordered ${fmtDate(r.last_ordered)} · no refill scheduled`)),
      h("button", { class: "btn sm", onclick: () => agentAction(`Set up a refill of ${r.sku} every 30 days`) }, "Subscribe & Save"),
      h("button", { class: "btn sm cart", onclick: () => ask(`buy ${r.sku}`) }, "Reorder now")))) : null,
    ...S.store.rows.filter(row=>row.id!=="recommended").map((row) => h("section", { class: "row-block shelf" + (row.id === "sale" ? " sale-shelf" : "") },
      h("div", { class: "shelf-head" }, h("h2", {}, row.title), h("span", { class: "small muted grow" }, row.subtitle),
        ["sale", "trending", "budget", "deals"].includes(row.id) ? h("a", { class: "small", href: `#/search?row=${row.id}` }, "See all ›") : null),
      carousel(row.items))),
    S.wish.length ? h("section", { class: "row-block shelf" },
      h("div", { class: "shelf-head" }, h("h2", {}, "Your wishlist"), h("a", { class: "small", href: "#/wishlist" }, "See all")), carousel(S.wish.slice(0, 12))) : null,
    h("section", { class: "row-block shelf" },
      h("div", { class: "shelf-head" }, h("h2", {}, "Shop by category"), h("span", { class: "small muted" }, `${subs.reduce((n, x) => n + x.count, 0).toLocaleString("en-IN")} products in ${subs.length} categories`)),
      ...S.store.categories.map((c) => h("div", { class: "dept-block" },
        h("div", { class: "dept-title" }, icoDept(c.id, 18), h("b", {}, c.label), h("span", { class: "muted small" }, `${c.subcategories.reduce((n, x) => n + x.count, 0)} products`)),
        h("div", { class: "cat-grid" }, c.subcategories.map((x) =>
          h("a", { class: "cat-tile", href: `#/search?sub=${x.id}` }, h("span", { class: "em" }, pimage({ image: x.image, name: x.label, subcategory: x.id })),
            h("b", { class: "small" }, x.label), h("span", { class: "tiny muted" }, `${x.count} product${x.count === 1 ? "" : "s"}${x.from_price ? " · from " + inr(x.from_price) : ""}`))))))));
  $("main").replaceChildren(page);
}

async function showOffers() {
  const rows = S.store.rows;
  const sale = (rows.find((r) => r.id === "sale") || { items: [] }).items;
  const deals = (rows.find((r) => r.id === "deals") || { items: [] }).items;
  $("main").replaceChildren(h("div", { class: "page" },
    h("section", { class: "offers-hero" },
      h("div", {}, h("span", { class: "eyebrow light" }, ico("flame", 14), "Limited time"), h("h1", {}, "Offers & Mega sale"),
        h("p", {}, "Coupons are applied automatically: your Cart agent tries every code and keeps the best one. It can also negotiate with the merchant's agent.")),
      h("div", { class: "offers-timer" }, h("small", {}, "Today's deals end in"), countdown(h("b", {})))),
    h("section", { class: "row-block" }, h("div", { class: "shelf-head" }, h("h2", {}, "Coupons & bank offers")),
      h("div", { class: "offers" }, (S.store.offers || []).map(offerCard))),
    deals.length ? h("section", { class: "row-block shelf" }, h("div", { class: "shelf-head" }, h("h2", {}, "Today's deals for you"), h("a", { class: "small", href: "#/search?row=deals" }, "See all ›")), carousel(deals)) : null,
    sale.length ? h("section", { class: "row-block shelf sale-shelf" }, h("div", { class: "shelf-head" }, h("h2", {}, "Mega sale: 40% off and more"), h("a", { class: "small", href: "#/search?row=sale" }, "See all ›")), carousel(sale)) : null));
}

// ================================================================== search & browse
async function showSearch(params) {
  if(params.get("agent") && Live.latest?.persona===S.persona){
    $("main").replaceChildren(Live.latest.block.type==="budget_gap"?budgetBoard(Live.latest.block):decisionBoard(Live.latest.block));
    return;
  }
  const q = params.get("q") || "";
  const sub = params.get("sub") || "";
  const cat = params.get("cat") || "";
  const rowId = params.get("row") || (params.get("deals") === "1" ? "deals" : "");
  const deals = !!rowId;
  $("search-input").value = q;
  $("search-cat").value = sub;
  const main = $("main");
  main.replaceChildren(h("div", { class: "page" }, h("div", { class: "thinking" }, h("span", { class: "spinner" }), "Loading products…")));
  let items = [];
  let title = "";
  let catTotal = 0;
  let understood = null;   // speech fixes and model names the search understood
  let semantic = null;     // "searching by meaning" banner
  try {
    if (deals) {
      const ROWQ = { sale: "sort=discount", trending: "sort=popular", budget: "max_price=999&sort=popular" };
      const row = S.store.rows.find((r) => r.id === rowId) || { items: [], title: "Today's deals" };
      items = ROWQ[rowId] ? (await call(`/api/products?limit=48&${ROWQ[rowId]}`)).results : row.items;
      title = { sale: "Mega sale: 40% off and more", trending: "Trending now", budget: "Under ₹999" }[rowId] || row.title;
    } else if (cat && !q) {
      const c = S.store.categories.find((x) => x.id === cat);
      const lists = await Promise.all(c.subcategories.map((s) => call(`/api/products?subcategory=${s.id}&limit=${c.subcategories.length > 4 ? 24 : 60}&all=1`)));
      items = lists.flatMap((l) => l.results);
      title = c.label;
      catTotal = c.subcategories.reduce((n, x) => n + x.count, 0);
    } else {
      const res = await call(`/api/products?limit=${sub && !q ? 120 : 60}&all=1&q=${encodeURIComponent(q)}${sub ? "&subcategory=" + sub : ""}`);
      items = res.results;
      semantic = semanticBanner(res);
      title = q ? `“${res.corrected_query || q}”` : (SUB_LABEL[sub] || "All products");
      const names = (res.applied_constraints || {}).name_terms || [];
      if (res.heard || names.length) understood = { heard: res.heard || [], names, any: !!(res.applied_constraints || {}).name_any };
    }
  } catch (e) { main.replaceChildren(h("div", { class: "page" }, h("div", { class: "err" }, e.message))); return; }

  const f = { price: "", rating: 0, brands: new Set(), stock: false, fast: false, sort: "relevance" };
  const grid = h("div", { class: "grid" });
  const count = h("span", { class: "muted" });
  const brands = [...new Set(items.map((p) => p.brand))].sort();
  const apply = () => {
    let list = items.filter((p) => {
      if (f.rating && p.rating < f.rating) return false;
      if (f.brands.size && !f.brands.has(p.brand)) return false;
      if (f.stock && !p.in_stock) return false;
      if (f.fast && !(p.in_stock && p.delivery_days <= 2)) return false;
      if (f.price) { const [lo, hi] = f.price.split("-").map(Number); if (p.price < lo || (hi && p.price > hi)) return false; }
      return true;
    });
    const sorters = { price_asc: (a, b) => a.price - b.price, price_desc: (a, b) => b.price - a.price,
      rating: (a, b) => b.rating - a.rating, discount: (a, b) => pct(b) - pct(a) };
    if (sorters[f.sort]) list = [...list].sort(sorters[f.sort]);
    count.textContent = catTotal > items.length && list.length === items.length
      ? `Top ${list.length} of ${catTotal.toLocaleString("en-IN")} · pick a category to see all`
      : `${list.length} result${list.length === 1 ? "" : "s"}`;
    grid.replaceChildren(...(list.length ? list.map((p) => productCard(p, { comparable: true })) : [h("div", { class: "empty" },
      h("div", { class: "big" }, ico("search", 40)), h("p", {}, "No products match these filters."),
      h("button", { class: "btn ai", onclick: () => (q ? ask(q) : prefill(`I need ${(SUB_LABEL[sub] || title).toLowerCase()} `)) }, "✨ Ask the agent to find something close"))]));
  };
  const radio = (name, value, label, key) => {
    const r = h("input", { type: "radio", name, value, checked: String(f[key]) === String(value) });
    r.addEventListener("change", () => { f[key] = key === "rating" ? Number(value) : value; apply(); });
    return h("label", {}, r, label);
  };
  const check = (label, onChange) => { const c = h("input", { type: "checkbox" }); c.addEventListener("change", () => onChange(c.checked)); return h("label", {}, c, label); };
  const sortSel = h("select", { "aria-label": "Sort by" },
    [["relevance", "Sort: Featured"], ["price_asc", "Price: Low to High"], ["price_desc", "Price: High to Low"], ["rating", "Customer rating"], ["discount", "Discount"]]
      .map(([v, l]) => h("option", { value: v }, l)));
  sortSel.addEventListener("change", () => { f.sort = sortSel.value; apply(); });
  const c = cat ? S.store.categories.find((x) => x.id === cat) : (sub ? S.store.categories.find((x) => x.id === CAT_OF[sub]) : null);
  const page = h("div", { class: "page" },
    h("div", { class: "search-layout" },
      h("aside", { class: "filters" },
        h("h3", {}, "Price"), radio("price", "", "Any price", "price"), radio("price", "0-1000", "Under ₹1,000", "price"),
        radio("price", "1000-5000", "₹1,000 – ₹5,000", "price"), radio("price", "5000-10000", "₹5,000 – ₹10,000", "price"),
        radio("price", "10000-0", "Over ₹10,000", "price"),
        h("h3", {}, "Customer rating"), radio("rating", 0, "Any rating", "rating"), radio("rating", 4, "4★ & above", "rating"), radio("rating", 4.5, "4.5★ & above", "rating"),
        h("h3", {}, "Availability"), check("In stock only", (v) => { f.stock = v; apply(); }), check("Delivery in 2 days", (v) => { f.fast = v; apply(); }),
        brands.length > 1 ? h("h3", {}, "Brand") : null,
        brands.length > 1 ? brands.map((b) => check(b, (v) => { v ? f.brands.add(b) : f.brands.delete(b); apply(); })) : null),
      h("section", {},
        deals ? null : h("div", { class: "ai-banner" }, h("span", { class: "spark" }, ico("spark", 22)),
          h("div", { class: "grow" }, h("b", {}, "Not sure which one to pick?"),
            h("div", { class: "small muted" }, "Tell the agent your budget, size, rating and delivery date. It only shows products that meet every requirement and explains why.")),
          h("button", { class: "btn ai", onclick: () => (q ? ask(q) : prefill(`I need ${(SUB_LABEL[sub] || title).toLowerCase()} `)) }, ico("spark", 16), "Ask CartPilot")),
        c ? h("div", { class: "subcat-pills" },
          h("a", { class: "chip" + (!sub ? " on" : ""), href: `#/search?cat=${c.id}` }, icoDept(c.id, 16), h("span", {}, "All " + c.label),
            h("span", { class: "cnt" }, c.subcategories.reduce((n, x) => n + x.count, 0))),
          c.subcategories.map((s) =>
          h("a", { class: "chip" + (s.id === sub ? " on" : ""), href: `#/search?sub=${s.id}` },
            h("span", { class: "chip-img" }, pimage({ image: s.image, name: s.label, subcategory: s.id })), h("span", {}, s.label), h("span", { class: "cnt" }, s.count)))) : null,
        h("div", { class: "results-head" }, h("h1", { class: "page-title grow" }, title), count, sortSel),
        understood ? h("div", { class: "understood-bar" }, ico("spark", 15),
          understood.heard.map((x) => h("span", {}, "Heard ", h("s", {}, x.heard), " as ", h("b", {}, x.meant))),
          understood.names.length ? h("span", {}, "Showing only ", h("b", {}, understood.names.map((t) => /\d/.test(t) ? t.toUpperCase() : t[0].toUpperCase() + t.slice(1)).join(understood.any ? " / " : " ")), " models") : null,
          understood.names.length ? h("a", { href: `#/search?q=${encodeURIComponent(q.replace(/\b\w+\b/g, (w) => understood.names.includes(w.toLowerCase().replace(/s$/, "")) ? "" : w).replace(/\s+/g, " ").trim())}` }, "See similar models") : null) : null,
        semantic,
        grid)));
  main.replaceChildren(page);
  apply();
}

// ================================================================== compare tray + agentic compare page
function toggleCompare(p, on) {
  S.compare = S.compare.filter((x) => x.sku !== p.sku);
  if (on) {
    if (S.compare.length >= 4) { toast("You can compare up to 4 products. Remove one first.", "bad"); syncCompareBoxes(); return; }
    if (S.compare.length && SUB_LABEL[S.compare[0].subcategory] && S.compare[0].subcategory !== p.subcategory)
      toast(`Comparing across categories (${SUB_LABEL[S.compare[0].subcategory]} and ${SUB_LABEL[p.subcategory] || "other"}). Specs may not line up.`, "info", 3000);
    S.compare.push(p);
  }
  syncCompareBoxes();
  renderCompareTray();
}

function syncCompareBoxes() {
  document.querySelectorAll("input[data-cmp]").forEach((b) => { b.checked = S.compare.some((x) => x.sku === b.dataset.cmp); });
}

function clearCompare() {
  S.compare = [];
  syncCompareBoxes();
  renderCompareTray();
  if ((location.hash || "").startsWith("#/compare")) nav("#/home");
}

function renderCompareTray() {
  const tray = $("compare-tray");
  const n = S.compare.length;
  tray.hidden = !n || (location.hash || "").startsWith("#/compare");
  if (tray.hidden) { tray.replaceChildren(); return; }
  tray.replaceChildren(
    h("div", { class: "ct-items" }, S.compare.map((p) => h("div", { class: "ct-item", title: p.name },
      h("span", { class: "ct-img" }, pimage(p)),
      h("button", { class: "ct-x", "aria-label": "Remove " + p.name, title: "Remove", onclick: () => toggleCompare(p, false) }, ico("close", 12)))),
      Array.from({ length: Math.max(0, 2 - n) }, () => h("div", { class: "ct-item empty" }, ico("plus", 16)))),
    h("div", { class: "ct-text" }, h("b", {}, `Compare ${n} item${n > 1 ? "s" : ""}`), h("small", {}, n < 2 ? "Add one more product" : "The agent will pick a winner")),
    h("button", { class: "btn sm ct-clear", onclick: clearCompare }, "Clear all"),
    h("button", { class: "btn sm ct-go", onclick: openCompare, disabled: n < 2 }, ico("compare", 16), "Compare now"));
}

function openCompare() {
  if (S.compare.length < 2) { toast("Pick at least two products to compare.", "info"); return; }
  closeOverlays();
  S.lastRoute = null;
  nav("#/compare");
}

const fmtCell = (fmt, v) => {
  if (v === null || v === undefined || v === "") return "–";
  switch (fmt) {
    case "inr": return inr(v);
    case "pct": return v ? `${v}% off` : "–";
    case "star": return `${v} ★`;
    case "int": return Number(v).toLocaleString("en-IN");
    case "days": return v <= 0 ? "Today" : v === 1 ? "Tomorrow" : `${v} days`;
    case "months": return v ? `${v} months` : "None";
    case "rdays": return v ? `${v} days` : "No returns";
    default: return attrText(v);
  }
};

async function showCompare() {
  renderCompareTray();
  const main = $("main");
  if (S.compare.length < 2) {
    main.replaceChildren(h("div", { class: "page" }, h("div", { class: "empty" }, h("div", { class: "big" }, ico("compare", 40)),
      h("p", {}, "Tick “Compare” on two to four products, then press Compare now."), h("a", { class: "btn", href: "#/home" }, "Browse products"))));
    return;
  }
  main.replaceChildren(h("div", { class: "page" }, h("div", { class: "thinking" }, h("span", { class: "spinner" }), "Your agent is comparing these products…")));
  let res;
  try { res = await call("/api/compare", { method: "POST", body: { skus: S.compare.map((p) => p.sku) } }); }
  catch (e) { main.replaceChildren(h("div", { class: "page" }, h("div", { class: "err" }, e.message))); return; }
  const prods = res.products;
  prods.forEach(remember);
  const v = res.verdict;
  const by = Object.fromEntries(prods.map((p) => [p.sku, p]));
  let diffOnly = false;
  const table = h("table", { class: "cmp-table" });
  const draw = () => {
    const rows = res.rows.filter((r) => !diffOnly || new Set(r.values.map((x) => JSON.stringify(x))).size > 1);
    table.replaceChildren(
      h("thead", {}, h("tr", {}, h("th", { class: "cmp-corner" }, h("b", {}, `${prods.length} products`), h("label", { class: "small" },
        (() => { const c = h("input", { type: "checkbox", checked: diffOnly }); c.addEventListener("change", () => { diffOnly = c.checked; draw(); }); return c; })(), " Only differences")),
        prods.map((p) => h("th", { "data-choice":p.sku, class: p.sku === v.winner ? "win" : "" },
          p.sku === v.winner ? h("span", { class: "cmp-crown" }, ico("star", 12), "Agent's pick") : null,
          h("button", { class: "cmp-rm", title: "Remove", "aria-label": "Remove " + p.name, onclick: () => { toggleCompare(p, false); S.lastRoute = null; showCompare(); } }, ico("close", 14)),
          h("button", { class: "cmp-img", onclick: () => openProduct(p.sku) }, pimage(p)),
          h("button", { class: "cmp-name", onclick: () => openProduct(p.sku) }, p.name),
          h("div", { class: "price-row" }, h("span", { class: "price" }, inr(p.price)), p.mrp > p.price ? h("span", { class: "mrp" }, inr(p.mrp)) : null),
          h("div", { class: "small muted" }, (v.good_for.find((g) => g.sku === p.sku) || {}).text || ""),
          qtySlot(p))))),
      h("tbody", {}, rows.map((r) => h("tr", {}, h("th", {}, r.label),
        r.values.map((val, i) => { const win = (r.best || []).includes(i); return h("td", { class: win ? "best" : "" }, fmtCell(r.fmt, val), win ? h("span", { class: "best-pill" }, "Best") : null); })))));
  };
  draw();
  table.addEventListener("agent-choice",e=>{v.winner=e.detail;draw();});
  const follow = h("input", { placeholder: "Ask about these, e.g. which is better for the gym?", "aria-label": "Ask the agent about these products" });
  const askForm = h("form", { class: "cmp-ask" }, ico("spark", 18), follow, h("button", { class: "btn sm ai", type: "submit" }, "Ask"));
  askForm.addEventListener("submit", (e) => { e.preventDefault(); const q = follow.value.trim(); if (!q) return; ask(q); });
  main.replaceChildren(h("div", { class: "page" },
    h("div", { class: "results-head" }, h("h1", { class: "page-title grow" }, "Compare"),
      h("a", { class: "btn sm ghost", href: "#/home" }, ico("plus", 14), "Add more"), h("button", { class: "btn sm ghost", onclick: clearCompare }, ico("trash", 14), "Clear all")),
    h("section", { class: "cmp-verdict" },
      h("div", { class: "cv-head" }, h("span", { class: "cv-orb" }), h("div", { class: "grow" }, h("b", {}, "Agent's verdict"),
        h("small", {}, v.by === "agent" ? "Written by your shopping agent from the table below" : "Worked out from ratings, price, delivery and specs"))),
      h("p", { class: "cv-summary" }, v.summary),
      h("div", { class: "cv-picks" }, (() => {
        // one card per product: "Best overall · Best value" instead of repeating the same item four times
        const groups = [];
        for (const pk of v.picks) { const g = groups.find((x) => x.sku === pk.sku); if (g) g.labels.push(pk.label); else groups.push({ sku: pk.sku, labels: [pk.label], why: pk.why }); }
        return groups.map((g, k) => { const p = by[g.sku]; return h("button", { class: "cv-pick" + (k === 0 ? " top" : ""), onclick: () => openProduct(g.sku) },
          h("span", { class: "cv-img" }, pimage(p)), h("span", { class: "grow" }, h("small", {}, g.labels.join(" · ")), h("b", {}, p.name), h("span", { class: "tiny muted" }, g.why))); });
      })()),
      askForm),
    h("div", { class: "cmp-wrap" }, table)));
}

const attrText = (v) => v === undefined || v === null ? "–" : v === true ? "Yes" : v === false ? "No" : Array.isArray(v) ? v.join(", ") : String(v);

// ================================================================== product details drawer
async function openProduct(sku, opts = {}) {
  const d = $("product-drawer");
  d.dataset.sku = String(sku).toUpperCase();
  openDrawer(d);
  suggestSoon();
  d.replaceChildren(h("div", { class: "drawer-head" }, h("h3", {}, "Loading…"), closeBtn()));
  let p;
  try { p = await call(`/api/products/${sku}`); } catch (e) { d.append(h("div", { class: "drawer-body err" }, e.message)); return; }
  remember(p);
  if(!opts.live && !Live.running) saveView(p);
  const off = pct(p);
  const similar = h("div", {});
  const reviewsBox = h("div", { id: "pd-reviews", class: "pd-reviews" }, h("div", { class: "small muted" }, "Loading reviews…"));
  const imgs = (p.images && p.images.length ? p.images : [p.image]).filter(Boolean);
  const main = h("div", { class: "pd-main" }, pimage(p));
  const gallery = h("div", { class: "pd-gallery" },
    h("div", { class: "pd-photo " + tint(p.subcategory) }, main, off >= 5 ? h("span", { class: "deal" }, `-${off}%`) : null, wishBtn(p)),
    imgs.length > 1 ? h("div", { class: "pd-thumbs" }, imgs.map((src, i) => h("button", { class: "pd-th" + (i ? "" : " on"), "aria-label": `Photo ${i + 1}`,
      onclick: (e) => { main.replaceChildren(pimage({ ...p, image: src, images: [] })); e.currentTarget.parentElement.querySelectorAll(".pd-th").forEach((b) => b.classList.remove("on")); e.currentTarget.classList.add("on"); } },
      pimage({ image: src, emoji: p.emoji, name: p.name })))) : null);
  d.replaceChildren(
    h("div", { class: "drawer-head" }, h("h3", {}, p.brand), closeBtn()),
    h("div", { class: "drawer-body" },
      gallery,
      h("h2", { style: "margin:0;font-size:20px" }, p.name),
      h("div", { class: "row wrap" }, ratingRow(p), h("button", { class: "btn link small", onclick: () => reviewsBox.scrollIntoView({ behavior: "smooth" }) }, "See reviews"),
        h("span", { class: "small muted" }, `${SUB_LABEL[p.subcategory] || p.subcategory} · SKU ${p.sku}`)),
      h("div", { class: "price-row" }, off ? h("span", { class: "off", style: "font-size:20px;color:var(--deal)" }, `-${off}%`) : null,
        h("span", { class: "price", style: "font-size:28px" }, inr(p.price)), off ? h("span", { class: "mrp" }, "M.R.P. " + inr(p.mrp)) : null),
      h("div", { class: "tiny muted" }, p.source==="showcase" || p.source==="benchmark" ? "Simulated listing, ratings and reviews · Illustrative image" : "Sample listing · Demo prices"),
      deliveryLine(p),
      codLine(p),
      voucherStrip(p),
      h("div", { class: "pd-badges" },
        h("span", {}, ico("return", 18), h("b", {}, p.return_days ? `${p.return_days}-day` : "Non"), p.return_days ? "returns" : "-returnable"),
        h("span", {}, ico("shieldCheck", 18), h("b", {}, p.warranty_months ? `${p.warranty_months}-month` : "No"), "warranty"),
        h("span", {}, ico("truck", 18), h("b", {}, "Delivery"), "at checkout"),
        h("span", {}, ico("card", 18), h("b", {}, "Secure"), "approval")),
      p.security_note ? h("div", { class: "security-note" }, "🛡️ " + p.security_note) : null,
      h("div", { class: "row pd-buy" }, h("div", { class: "grow" }, qtySlot(p, true)),
        h("button", { class: "btn buy lg grow", onclick: () => buyNow(p), disabled: !p.in_stock }, "Buy now")),
      h("div", { class: "row" },
        h("button", { class: "btn ai grow", onclick: () => askAbout(p) }, ico("chat", 16), "Ask about this product"),
        h("button", { class: "btn grow", onclick: () => ask(`summarize reviews for ${p.sku}`) }, ico("star", 16), "Summarize reviews")),
      h("div", { class: "row" },
        h("button", { class: "btn grow", onclick: () => ask(`${SUB_LABEL[p.subcategory] || p.subcategory} under ${inr(Math.round(p.price * 1.1))}`) }, ico("spark", 16), "Find alternatives"),
        h("label", { class: "row small grow", style: "justify-content:center" }, (() => { const c = h("input", { type: "checkbox", checked: S.compare.some((x) => x.sku === p.sku), "data-cmp": p.sku });
          c.addEventListener("change", () => toggleCompare(p, c.checked)); return c; })(), "Add to compare")),
      (p.highlights || []).length ? h("div", {}, h("h4", { style: "margin:6px 0" }, "About this item"),
        h("ul", { class: "pd-bullets" }, p.highlights.map((x) => h("li", {}, x)))) :
        (p.description ? h("div", {}, h("h4", { style: "margin:6px 0" }, "About this item"), h("p", { class: "small", style: "margin:0" }, p.description)) : null),
      Object.keys(p.attributes || {}).length ? h("div", {}, h("h4", { style: "margin:6px 0" }, "Specifications"),
        h("table", { class: "attr-table" }, Object.entries(p.attributes || {}).map(([k, v]) =>
          h("tr", {}, h("td", {}, k.replace(/_/g, " ")), h("td", {}, attrText(v)))),
          h("tr", {}, h("td", {}, "brand"), h("td", {}, p.brand)))) : null,
      similar,
      reviewsBox,
      h("div", { class: "tiny muted" }, p.source === "amazon.in" ? "Listing, photos and reviews: Amazon.in public dataset (Jan 2023 snapshot)." :
        p.source === "dummyjson" ? "Listing and photos: DummyJSON public product catalog." : "")));
  loadReviews(p, reviewsBox).then(() => { if (opts.section === "reviews") reviewsBox.scrollIntoView({ behavior: "smooth", block: "start" }); });
  if (await productRecs(p, similar)) return;
  try {
    const res = await call(`/api/products?subcategory=${p.subcategory}&limit=10`);
    const others = res.results.filter((x) => x.sku !== p.sku).slice(0, 8);
    if (others.length) similar.replaceChildren(h("h4", { style: "margin:6px 0" }, "Similar products"), carousel(others));
  } catch (_) { /* optional */ }
}

async function loadReviews(p, box) {
  try {
    const r = await call(`/api/products/${p.sku}/reviews`);
    const bars = Object.entries(r.star_split_pct).sort((a, b) => Number(b[0]) - Number(a[0])).map(([k, v]) => h("div", { class: "rv-bar" }, h("span", {}, `${k} ★`),
      h("div", { class: "track" }, h("span", { style: `width:${v}%` })), h("span", { class: "muted" }, `${v}%`)));
    box.replaceChildren(h("h4", { style: "margin:6px 0" }, ["showcase","benchmark"].includes(p.source) ? "Simulated reviews" : "Sample reviews"),
      r.critical_first ? h("div", { class: "mem-note" }, "🧠 ", r.memory_note, " ", h("a", { href: "#/memory" }, "Change")) : null,
      h("div", { class: "rv-grid" },
        h("div", { class: "stack", style: "gap:3px" }, h("div", { class: "rv-big" }, h("b", {}, r.average_rating), " out of 5"),
          h("div", { class: "tiny muted" }, `${Number(r.review_count).toLocaleString("en-IN")} global ratings`), bars),
        h("div", { class: "stack" }, r.liked.length ? h("b", { class: "small" }, "Customers like") : null,
          h("div", { class: "row wrap", style: "gap:6px" }, r.liked.map((x) => h("span", { class: "theme pos" }, `✓ ${x.theme}`))),
          r.disliked.length ? h("b", { class: "small" }, "Some mention") : null,
          h("div", { class: "row wrap", style: "gap:6px" }, r.disliked.map((x) => h("span", { class: "theme neg" }, `! ${x.theme}`))),
          h("button", { class: "btn sm ai", onclick: () => ask(`summarize reviews for ${p.sku}`) }, "✨ Summarize with AI"))),
      h("div", { class: "rv-list" }, (r.highlights || []).map(reviewItem)));
  } catch (e) { box.replaceChildren(h("div", { class: "small muted" }, "Reviews are not available right now.")); }
}

function reviewItem(q) {
  return h("div", { class: "rv-item" },
    h("div", { class: "rv-who" }, h("span", { class: "avatar xs " + avClass(q.author) }, String(q.author || "C").slice(0, 1).toUpperCase()), h("b", { class: "small" }, q.author)),
    h("div", {}, q.stars ? h("span", { class: "rv-stars" }, "★".repeat(q.stars) + "☆".repeat(5 - q.stars)) : null, q.title ? h("b", { class: "small" }, " " + q.title) : null),
    h("div", { class: "tiny muted" }, [q.date ? `Reviewed on ${fmtDate(q.date)}` : "Reviewed in India", "Demo catalogue"].join(" · ")),
    h("div", { class: "small" }, q.text));
}

function codLine(p) {
  const c = p.cod || { available: p.pay_on_delivery, reason: "" };
  return h("div", { class: "cod-line" + (c.available ? "" : " no") }, ico(c.available ? "cash" : "card", 16),
    c.available ? h("span", {}, h("b", {}, "Pay on Delivery"), " available · cash or UPI at your door") :
      h("span", {}, h("b", {}, "Prepaid only"), ` · ${c.reason || "Pay on Delivery not available"}`));
}

function voucherStrip(p) {
  const vs = p.vouchers || [];
  if (!vs.length) return null;
  const best = vs.find((v) => v.eligible);
  return h("div", { class: "vstrip" },
    h("div", { class: "vstrip-head" }, ico("tag", 15), h("b", {}, best ? `Save ${inr(best.saving)} with a voucher` : "Vouchers for this item"),
      h("span", { class: "tiny muted" }, "Your agent applies the best one at checkout")),
    h("div", { class: "vlist" }, vs.map((v) => h("div", { class: "vcoupon" + (v.eligible ? "" : " locked") },
      h("span", { class: "vcode" }, v.code),
      h("span", { class: "grow" }, h("b", {}, v.eligible ? `Save ${inr(v.saving)}` : v.hint), h("small", {}, v.label)),
      h("button", { class: "btn link small", onclick: () => { navigator.clipboard && navigator.clipboard.writeText(v.code).catch(() => {}); toast(`Voucher ${v.code} copied`, "ok", 1800); } }, "Copy")))));
}

function askAbout(p) {
  // Attach the product to the next question, like adding a file to a ChatGPT message.
  S.focus = { sku: p.sku, name: p.name, emoji: p.emoji };
  Pilot.show();
  Pilot.composer._showCtx && Pilot.composer._showCtx();
  const ta = Pilot.composer.querySelector("textarea");
  if (ta) { ta.placeholder = `Ask about ${p.name}… e.g. is it worth it?`; ta.focus(); }
}

// ================================================================== cart
function setCart(cart) {
  S.cart = cart;
  $("cart-count").textContent = cart ? cart.item_count : 0;
  for (const li of (cart && cart.items) || []) S.subInfo[li.sku] = Object.assign(S.subInfo[li.sku] || {}, { image: li.image || (S.subInfo[li.sku] || {}).image, emoji: li.emoji, name: li.name });
  if (!$("cart-drawer").hidden) renderCartDrawer();
  refreshQtySlots();
}

async function refreshCart() { try { setCart(await call("/api/cart")); } catch (_) {} }

async function addToCart(sku, name, fromEl) {
  try {
    setCart(await call("/api/cart/items", { method: "POST", body: { sku, qty: 1 } }));
    flyToCart(fromEl, "+1");
    toast(`✓ Added to cart${name ? ": " + name : ""} · ${cartQty(sku)} in cart`, "ok", 2200);
  } catch (e) { toast(e.message, "bad"); }
}

async function setQty(sku, qty, fromEl) {
  const before = cartQty(sku);
  try {
    setCart(await call(`/api/cart/items/${sku}`, qty <= 0 ? { method: "DELETE" } : { method: "PUT", body: { qty } }));
    if (qty > before) flyToCart(fromEl, "+1");
    else if (fromEl) flyToCart(null, "");
    if (qty <= 0) toast("Removed from cart", "info", 1600);
  } catch (e) { toast(e.message, "bad"); }
}

function buyNow(p) {
  // Buying always goes through the Checkout Agent and the Trusted Surface approval sheet.
  ask(`buy ${p.sku}`);
}

function openCart() {
  openDrawer($("cart-drawer"));
  renderCartDrawer();
}

function priceAdvisor(c) {
  const paths = c.price_paths || [];
  if (!paths.length) return null;
  const best = paths[0], delta = c.total - best.total;
  const limit = S.profile.guardrails?.per_order_limit;
  const label = p => p.negotiated ? "Negotiated" : (p.code || "No voucher");
  const apply = async e => {
    e.currentTarget.disabled = true;
    try {
      setCart(await call("/api/cart/voucher", best.code ? {method:"POST",body:{code:best.code}} : {method:"DELETE"}));
    } catch (err) { toast(err.message, "bad"); renderCartDrawer(); }
  };
  return h("section", {class:"price-advisor"},
    h("div",{class:"row"},ico("spark",16),h("b",{},delta > 0 ? "Save " + inr(delta) + " after delivery" : "Best available voucher total")),
    h("div", {class:"row between"}, h("span",{},label(best) + " · " + inr(best.total)), delta > 0 ?
      h("button",{class:"btn sm primary",onclick:apply},best.code ? "Apply " + best.code : "Remove voucher") : null),
    limit ? h("div",{class:"small"},inr(Math.abs(limit-best.total)) + (best.total > limit ? " over" : " below") + " your per-order limit at this price") : null,
    h("details",{}, h("summary",{}, "Compare delivered prices (" + paths.length + ")"),
      paths.map(p => h("div",{class:"path-row"},h("span",{},label(p)),h("span",{},inr(p.shipping)+" delivery"),h("b",{},inr(p.total)))),
      h("small",{}, "One voucher per order. Changing it resets negotiation. Delivery costs ₹49 below ₹499 after discounts. Express adds ₹99.")));
}

function renderCartDrawer() {
  const d = $("cart-drawer");
  const c = S.cart || { items: [] };
  if (!c.items.length) {
    d.replaceChildren(h("div", { class: "drawer-head" }, h("h3", {}, "Your cart"), closeBtn()),
      h("div", { class: "drawer-body" }, h("div", { class: "empty" }, h("div", { class: "big" }, "🛒"), h("p", {}, "Your cart is empty."),
        h("button", { class: "btn ai", onclick: () => nav("#/chat") }, "✨ Ask the agent to find something"))));
    return;
  }
  const saved = (c.subtotal >= 499 ? c.subtotal : c.subtotal + 49) + (c.speed === "express" ? 99 : 0) - c.total;
  d.replaceChildren(
    h("div", { class: "drawer-head" }, h("h3", {}, `Your cart (${c.item_count})`), closeBtn()),
    h("div", { class: "drawer-body" },
      c.items.map((li) => h("div", { class: "cart-line" },
        thumb(li.sku, li.emoji),
        h("div", { class: "stack", style: "gap:4px" },
          h("button", { class: "ptitle", style: "min-height:0", onclick: () => openProduct(li.sku) }, li.name),
          h("div", { class: "row" }, h("b", {}, inr(li.unit_price)), h("span", { class: "small muted" }, "each")),
          h("div", { class: "row" },
            h("span", { class: "qty" }, h("button", { onclick: () => setQty(li.sku, li.qty - 1), "aria-label": "Decrease" }, li.qty === 1 ? "🗑" : "−"),
              h("span", {}, li.qty), h("button", { onclick: () => setQty(li.sku, li.qty + 1), "aria-label": "Increase" }, "+")),
            h("button", { class: "btn link small", onclick: () => setQty(li.sku, 0) }, "Delete"),
            h("b", { style: "margin-left:auto" }, inr(li.line_total)))))),
      cartRecsSlot(c),
      budgetSlot(c),
      priceAdvisor(c), cartVoucherRow(c),
      c.negotiation_log && c.negotiation_log.length ? negotiationView(c.negotiation_log, c.negotiated ? c.negotiated.amount : 0) : null,
      priceBox({ subtotal: c.subtotal, coupon: c.coupon ? c.coupon.saving : 0, couponCode: c.coupon ? c.coupon.code : "",
        negotiated: c.negotiated ? c.negotiated.amount : 0, shipping: c.shipping, total: c.total, items: c.item_count, tax: c.tax })),
    h("div", { class: "drawer-foot" },
      h("div", { class: "row between" }, h("span", {}, `Total (${c.item_count} item${c.item_count > 1 ? "s" : ""}):`), h("b", { style: "font-size:18px" }, inr(c.total))),
      h("button", { class: "btn buy lg block", onclick: () => ask("Checkout my cart") }, "Proceed to checkout"),
      h("button", { class: "btn block", onclick: () => ask("Negotiate a better price for my cart") }, "🤝 Ask my agent to negotiate a better price"),
      h("div", { class: "tiny muted", style: "text-align:center" }, saved > 0 ? `You're saving ${inr(saved)} on this order. ` : "",
        "The Checkout Agent prepares a merchant-signed order. Nothing is charged until you approve it.")));
}

function cartVoucherRow(c) {
  const box = h("div", { class: "vrow" });
  const draw = (open, list) => {
    box.replaceChildren(
      h("div", { class: "row" }, ico("tag", 18),
        h("div", { class: "grow" }, c.coupon ? h("b", {}, `${c.coupon.code} applied · −${inr(c.coupon.saving)}`) : h("b", {}, "Apply a voucher"),
          h("div", { class: "tiny muted" }, c.coupon ? c.coupon.label : "Or leave it to your agent: it picks the best one at checkout")),
        h("button", { class: "btn sm", onclick: async () => { if (open) return draw(false); try { draw(true, (await call("/api/cart/vouchers")).vouchers); } catch (e) { toast(e.message, "bad"); } } }, open ? "Close" : (c.coupon ? "Change" : "View"))),
      ...(open ? [voucherPicker(list, c.coupon && c.coupon.code, async (code) => {
        try { setCart(code ? await call("/api/cart/voucher", { method: "POST", body: { code } }) : await call("/api/cart/voucher", { method: "DELETE" }));
          toast(code ? `✓ ${code} applied` : "Voucher removed", "ok", 1800); } catch (e) { toast(e.message, "bad"); }
      })] : []));
  };
  draw(false);
  return box;
}

function voucherPicker(list, applied, pick) {
  const input = h("input", { class: "vinput", placeholder: "Enter voucher code", "aria-label": "Voucher code" });
  return h("div", { class: "vpick" },
    h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); if (input.value.trim()) pick(input.value.trim().toUpperCase()); } }, input, h("button", { class: "btn sm primary" }, "Apply")),
    (list || []).map((v) => h("div", { class: "vcoupon" + (v.eligible ? "" : " locked") + (v.code === applied ? " on" : "") },
      h("span", { class: "vcode" }, v.code),
      h("span", { class: "grow" }, h("b", {}, v.eligible ? `Save ${inr(v.saving)}` : v.hint), h("small", {}, v.label)),
      v.code === applied ? h("button", { class: "btn link small", onclick: () => pick(null) }, "Remove")
        : h("button", { class: "btn sm", disabled: !v.eligible, onclick: () => pick(v.code) }, "Apply"))));
}

function priceBox(t) {
  const save = (t.coupon || 0) + (t.negotiated || 0);
  return h("div", { class: "price-box" }, h("h4", {}, "Price details"),
    h("div", { class: "ln" }, h("span", {}, `Price (${t.items || 1} item${(t.items || 1) > 1 ? "s" : ""})`), h("span", {}, inr(t.subtotal))),
    t.coupon ? h("div", { class: "ln good" }, h("span", {}, `Voucher ${t.couponCode || ""}`), h("span", {}, "− " + inr(t.coupon))) : null,
    t.negotiated ? h("div", { class: "ln good" }, h("span", {}, "Negotiated by your agent"), h("span", {}, "− " + inr(t.negotiated))) : null,
    h("div", { class: "ln" }, h("span", {}, "Delivery charges"), h("span", { class: t.shipping ? "" : "good" }, t.shipping ? inr(t.shipping) : "FREE")),
    h("div", { class: "ln total" }, h("span", {}, "Total amount"), h("span", {}, inr(t.total))),
    gstLine(t.tax),
    save ? h("div", { class: "save" }, `You will save ${inr(save)} on this order`) : null);
}

function negotiationView(log, saved) {
  return h("div", { class: "bcard" },
    h("div", { class: "head" }, h("span", {}, "🤝"), h("span", { class: "grow" }, "Agent-to-agent negotiation"), saved ? h("span", { class: "badge ok" }, `saved ${inr(saved)}`) : null),
    h("div", { class: "nego" }, log.map((r) => [
      h("div", { class: "line you" }, h("span", { class: "who", title: "Your shopping agent" }, "🛒"), h("div", { class: "b" }, r.shopper_agent)),
      h("div", { class: "line merchant" }, h("span", { class: "who", title: "Merchant's agent" }, "🏪"), h("div", { class: "b" }, String(r.merchant_agent).replace(/^Merchant agent:\s*/, "")))])),
    h("div", { class: "tiny muted" }, "The merchant agent can't go below a hidden margin floor, whatever either side says."));
}

// ================================================================== chat: storage
function currentChat() { return S.chats.find((c) => c.id === S.chatId) || null; }
function saveChats() {
  S.chats.sort((a, b) => b.updated - a.updated);
  S.chats = S.chats.slice(0, 20);
  for (const c of S.chats) c.turns = c.turns.slice(-40);
  local.set("chats", S.chats);
}
function shortTitle(t) {
  t = String(t).replace(/\s+/g, " ").trim();
  if (t.length <= 56) return t;
  const cut = t.slice(0, 56);
  return cut.slice(0, cut.lastIndexOf(" ") > 30 ? cut.lastIndexOf(" ") : 56) + "…";
}

function newChatRecord(title) {
  const id = "c" + Math.random().toString(36).slice(2, 12);
  S.chats.unshift({ id, title: shortTitle(title), updated: Date.now(), turns: [] });
  S.chatId = id;
  saveChats();
  renderChatList();
  return id;
}

function renderChatList() {
  const list = $("chat-list");
  if (!S.chats.length) { list.replaceChildren(h("div", { class: "small muted", style: "padding:4px 10px" }, "Your conversations with the agent appear here.")); return; }
  list.replaceChildren(...S.chats.map((c) => h("a", { class: "chat-item" + (c.id === S.chatId && (location.hash || "").startsWith("#/chat") ? " active" : ""), href: `#/chat/${c.id}`, title: c.title },
    h("span", { class: "t" }, c.title),
    h("button", { class: "x", title: "Delete chat", "aria-label": "Delete chat", onclick: (e) => { e.preventDefault(); e.stopPropagation(); deleteChat(c.id); } }, "✕"))));
}

function deleteChat(id) {
  S.chats = S.chats.filter((c) => c.id !== id);
  saveChats();
  if (S.chatId === id) { S.chatId = null; if ((location.hash || "").startsWith("#/chat")) nav("#/chat"); }
  renderChatList();
}

// ================================================================== chat: view
let thread = null;
let composerBox = null;
let chatScroller = null;    // the element that scrolls the active conversation (full-screen chat or assistant panel)

function showChat(id) {
  if (id && !S.chats.some((c) => c.id === id)) id = null;
  S.chatId = id;
  renderChatList();
  const chat = currentChat();
  thread = h("div", { class: "thread", "aria-live": "polite" });
  composerBox = composer({});
  const scroll = h("div", { class: "chat-scroll", id: "chat-scroll" }, thread);
  chatScroller = scroll;
  $("main").replaceChildren(h("div", { class: "chat-page" },
    h("div", { class: "chat-top" },
      h("span", { class: "title grow" }, chat ? chat.title : "New chat"),
      Voice.replyToggle(),
      h("button", { class: "badge info", title: "Watch the agent do it on the store, step by step", onclick: () => Live.enable(true) }, ico("eye", 14), "Live mode"),
      h("a", { class: "badge info", href: "#/connectors", title: "Connectors the agent may use" }, ico("plug", 14), `${S.connectors.connectors.length - S.disabled.size} connectors`)),
    scroll,
    h("div", { class: "composer-wrap" }, composerBox,
      h("div", { class: "composer-note" }, "CartPilot can make mistakes, so check important details. Payments always need your approval."))));
  if (!chat || !chat.turns.length) {
    const starters = starterList();
    thread.append(h("div", { class: "chat-empty" },
      h("h2", {}, "What are we shopping for today?"),
      h("p", { class: "muted" }, "Ask in your own words. I'll show my work: every agent hand-off, tool call and guardrail check."),
      h("div", { class: "starters", style: "grid-template-columns:repeat(2,1fr);max-width:720px" }, starters.map(([ico, label, prompt]) =>
        h("button", { class: "starter", onclick: () => ask(prompt), title: prompt }, h("span", { class: "ico" }, ico), label)))));
  } else {
    for (const t of chat.turns) thread.append(t.role === "user" ? userMsg(t.text) : botMsg(t, false));
    renderFollowups();
  }
  scrollChat(false);
  setTimeout(() => composerBox.querySelector("textarea").focus(), 0);
}

function scrollChat(smooth = true) {
  const sc = chatScroller && chatScroller.isConnected ? chatScroller : $("chat-scroll");
  if (!sc) return;
  if (window.Pilot && sc === Pilot.body) { Pilot.scroll(smooth); return; }
  const behavior = smooth ? "smooth" : "auto";
  if (sc.scrollHeight > sc.clientHeight + 4) sc.scrollTo({ top: sc.scrollHeight, behavior });
  else window.scrollTo({ top: document.body.scrollHeight, behavior });   // phones: the page itself scrolls
}

function composer(opts) {
  const ta = h("textarea", { rows: "1", maxlength: "2000", "aria-label": "Message CartPilot",
    placeholder: opts.big ? "e.g. wireless earphones under ₹5,000 delivered by Friday" : opts.compact ? "Ask me anything…" : "Message CartPilot…" });
  const send = h("button", { class: "send", type: "submit", title: "Send", "aria-label": "Send", disabled: true }, ico("send", 18));
  const menu = h("div", { class: "menu", hidden: true }, h("div", { class: "small muted", style: "padding:4px 10px" }, "Tools"),
    TOOLS.map((t) => h("button", { type: "button", onclick: () => { menu.hidden = true; useTool(t, ta); } },
      h("span", {}, t.icon), h("span", { class: "grow" }, h("div", {}, t.label), h("div", { class: "tiny muted" }, t.hint)),
      S.disabled.has(t.conn) ? h("span", { class: "badge muted" }, "off") : null)));
  const plus = h("button", { type: "button", class: "tool-btn", title: "Tools", "aria-label": "Tools" }, ico("plus", 16));
  plus.addEventListener("click", (e) => { e.stopPropagation(); const was = menu.hidden; closeComposerMenus(); menu.hidden = !was; });
  const conns = opts.compact ? null : h("a", { class: "tool-btn", href: "#/connectors", title: "Choose which connectors the agent may use" },
    ico("plug", 14), `${S.connectors.connectors.length - S.disabled.size}/${S.connectors.connectors.length}`);
  const ctxChip = h("div", { class: "ctx-chip", hidden: true });
  const showCtx = () => {
    const f = S.focus;
    ctxChip.hidden = !f;
    if (f) ctxChip.replaceChildren(ico("bag", 16), h("span", { class: "grow" }, "Asking about ", h("b", {}, f.name)),
      h("button", { type: "button", class: "icon-btn", title: "Remove", "aria-label": "Remove product", onclick: () => { S.focus = null; showCtx(); } }, ico("close", 14)));
  };
  showCtx();
  const mic = Voice.micButton(ta, () => form.requestSubmit());
  const form = h("form", { class: "composer" + (opts.compact ? " compact" : "") + (opts.big ? " big" : "") }, menu, ctxChip, ta, h("div", { class: "cbar" }, plus, conns, h("span", { class: "grow" }), mic, send));
  form._showCtx = showCtx;
  const resize = () => { ta.style.height = "auto"; ta.style.height = Math.min(200, ta.scrollHeight) + "px"; send.disabled = !ta.value.trim() || S.busy; };
  ta.addEventListener("input", resize);
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
  form.addEventListener("submit", (e) => { e.preventDefault(); const v = ta.value; if (!v.trim() || S.busy) return; ta.value = ""; resize(); ask(v); });
  form._resize = resize;
  return form;
}

function closeComposerMenus() { document.querySelectorAll(".composer .menu").forEach((m) => { m.hidden = true; }); }

function prefill(text) {
  if (!(location.hash || "").startsWith("#/chat")) { Pilot.prefill(text); return; }
  const ta = composerBox && composerBox.querySelector("textarea");
  if (ta) { ta.value = text; ta.focus(); ta.setSelectionRange(text.length, text.length); ta.dispatchEvent(new Event("input")); }
}

function useTool(t, ta) {
  if (S.disabled.has(t.conn)) toast(`The ${connName(t.conn)} connector is off. The agent will tell you it can't do this.`, "info", 4000);
  if (t.send) return ask(t.text);
  if (!ta) { Pilot.show(); ta = Pilot.composer.querySelector("textarea"); }
  if (ta) { ta.value = t.text; ta.focus(); ta.setSelectionRange(t.text.length, t.text.length); ta.dispatchEvent(new Event("input")); }
}

const connName = (id) => ((S.connectors.connectors.find((c) => c.id === id)) || { name: id }).name;

// ================================================================== chat: sending
async function ask(text) {
  text = String(text || "").trim();
  if (!text) return;
  if (S.liveMode && window.Live) return Live.instruct(text);
  if (S.busy) { toast("The agents are still working on your last message.", "info", 2500); return; }
  closeOverlays();
  if ((location.hash || "").startsWith("#/chat")) {
    if (!S.chatId) {
      newChatRecord(text);
      history.pushState(null, "", "#/chat/" + S.chatId);
      S.lastRoute = location.hash;
      showChat(S.chatId);
    }
  } else {
    // Everywhere else the conversation happens in the floating assistant, on top of the page you are on.
    Pilot.show();
    if (!S.chatId) { newChatRecord(text); Pilot.thread.replaceChildren(); }
    Pilot.renderedChat = S.chatId;
    Pilot.attach();
  }
  await streamTurn(text);
}

async function streamTurn(text) {
  const chat = currentChat();
  if (!chat.turns.length) { thread.replaceChildren(); chat.title = shortTitle(text); }
  chat.turns.push({ role: "user", text });
  chat.updated = Date.now();
  saveChats();
  renderChatList();
  const topTitle = document.querySelector(".chat-top .title");
  if (topTitle) topTitle.textContent = chat.title;
  document.querySelectorAll(".followups").forEach((el) => el.remove());
  thread.append(userMsg(text));
  const live = liveMsg();
  thread.append(live.el);
  scrollChat();
  setBusy(true);
  const t0 = performance.now();
  const events = [];
  try {
    let result = null;
    let error = null;
    const context = shoppingContext();
    S.focus = null;
    document.querySelectorAll(".composer").forEach((f) => f._showCtx && f._showCtx());
    await apiStream("/api/chat", { message: text, session_id: chat.id, stream: true, disabled_connectors: [...S.disabled], context, agent_id: S.agentId }, (ev, data) => {
      if (ev === "trace") { events.push(data); live.step(data); }
      else if (ev === "result") result = data;
      else if (ev === "error") error = data.error;
    });
    if (error) throw new Error(error);
    if (!result) throw new Error("No answer came back from the agents. Please try again.");
    const turn = { role: "assistant", text: result.text, blocks: result.blocks, mode: result.mode, usage: result.usage,
      fallbacks: result.fallbacks || [], trace: compactTrace(result.trace || events), secs: (performance.now() - t0) / 1000,
      suggestions: result.suggestions || [], handoff: result.handoff || null };
    if (result.handoff) Pilot.adopt(result.handoff.to);
    chat.turns.push(turn);
    chat.updated = Date.now();
    saveChats();
    live.el.replaceWith(botMsg(turn, true));
    renderFollowups();
    Pilot.notify();
    Voice.speak(turn.text);
    if (result.cart) setCart(result.cart);
    const appr = (result.blocks || []).find((b) => b.type === "approval");
    if (appr) setTimeout(() => (appr.kind === "subscription" ? openSubscriptionApproval(appr) : openApproval(appr)), 250);
  } catch (e) {
    if (e.status === 401) { signOut(); return; }
    live.el.replaceWith(h("div", { class: "msg bot" }, botAv(),
      h("div", { class: "content" }, h("div", { class: "err" }, "⚠️ " + e.message))));
  } finally {
    setBusy(false);
    scrollChat();
    refreshMetrics();
    refreshNotifications();
    { const last = (currentChat() || { turns: [] }).turns.slice(-1)[0];
      if (last && last.role === "assistant" && (last.suggestions || []).length) S.suggestions = last.suggestions;
      _sugKey = JSON.stringify(pageContext()) + "|" + (S.chatId || "") + "|" + ((currentChat() || { turns: [] }).turns.length); }
    renderChatList();
    syncNow();
  }
}

function renderFollowups() {
  document.querySelectorAll(".followups").forEach((el) => el.remove());
  const chat = currentChat();
  if (!chat || !thread) return;
  const last = chat.turns[chat.turns.length - 1];
  if (!last || last.role !== "assistant" || !(last.suggestions || []).length) return;
  thread.append(h("div", { class: "followups" }, h("span", { class: "fu-label" }, "Suggested next"),
    last.suggestions.map((x) => h("button", { class: "chip fu", title: x.prompt, onclick: () => ask(x.prompt) }, `${x.icon} ${x.label}`))));
}

function setBusy(on) {
  S.busy = on;
  document.querySelectorAll(".composer").forEach((f) => f._resize && f._resize());
}

function compactTrace(trace) {
  return (trace || []).map((e) => ({ kind: e.kind, agent: e.agent, agent_label: e.agent_label, emoji: e.emoji, title: e.title, ms: e.ms, t_ms: e.t_ms, ui: e.ui || null,
    ok: e.ok, detail: e.detail === null || e.detail === undefined ? null : (typeof e.detail === "string" ? e.detail : JSON.stringify(e.detail, null, 1)).slice(0, 1200) }));
}

function botAv() {
  const a = window.Pilot ? Pilot.agent() : null;
  return a && a.id !== "cartpilot" ? h("div", { class: "bot-av agent", style: `background:${a.color}` }, a.icon) : h("div", { class: "bot-av" }, h("span", { class: "mini-orb" }));
}

function userMsg(text) { return h("div", { class: "msg user" }, h("div", { class: "bubble" }, text)); }

function liveMsg() {
  const label = h("span", { class: "shimmer" }, "Thinking…");
  const steps = h("div", { class: "steps" });
  const box = h("details", { class: "activity", open: true }, h("summary", {}, h("span", { class: "spinner" }), label), steps);
  const el = h("div", { class: "msg bot" }, botAv(), h("div", { class: "content" }, box));
  return {
    el,
    step(ev) {
      if (ev.kind === "start" || ev.kind === "end") return;
      label.textContent = `${ev.agent_label}: ${ev.kind === "tool" ? "calling " + ev.title : ev.title}…`;
      steps.append(stepRow(compactTrace([ev])[0]));
      scrollChat();
    },
  };
}

const DETAIL_KINDS = new Set(["tool", "guardrail", "policy", "mandate", "fallback", "llm"]);

function stepRow(e) {
  const what = e.kind === "tool" ? e.title + "()" : e.title;
  const extra = e.ms !== undefined && e.ms !== null ? `${e.ms} ms` : "";
  return h("div", { class: "step " + e.kind },
    h("span", { class: "em" }, e.emoji),
    h("span", {}, h("span", { class: "who" }, e.agent_label), " · ", h("span", { class: "what" }, what), e.ok === false ? h("span", { class: "bad" }, " (failed)") : null),
    h("span", { class: "ms" }, extra),
    e.detail && DETAIL_KINDS.has(e.kind) ? h("details", {}, h("summary", {}, "details"), h("pre", {}, e.detail)) : null);
}

function botMsg(t, live) {
  const trace = (t.trace || []).filter((e) => e.kind !== "start" && e.kind !== "end");
  const tools = trace.filter((e) => e.kind === "tool").length;
  const guards = trace.filter((e) => ["guardrail", "policy"].includes(e.kind)).length;
  const agents = [...new Set(trace.filter((e) => !["orchestrator", "guardian"].includes(e.agent)).map((e) => e.agent_label))];
  const summary = [`Worked for ${(t.secs || 0).toFixed(1)}s`, agents.length ? agents.join(" → ") : null,
    `${tools} tool call${tools === 1 ? "" : "s"}`, guards ? `${guards} guardrail check${guards === 1 ? "" : "s"}` : null].filter(Boolean).join(" · ");
  const content = h("div", { class: "content" },
    t.handoff ? handoffNote(t.handoff) : null,
    trace.length ? h("details", { class: "activity" }, h("summary", {}, summary), h("div", { class: "steps" }, trace.map(stepRow))) : null,
    md(t.text),
    ...(t.blocks || []).filter((b) => !(t.live && (b.type === "products" || b.type==="compare" || (b.type==="budget_gap" && location.hash==="#/search?agent=1")))).map((b) => renderBlock(b, live, t.text)).filter(Boolean),
    h("div", { class: "msg-foot" },
      (t.trace || []).some((e) => e.ui) ? h("button", { class: "btn link small", title: "Replay what the agent did on the store, step by step", onclick: () => Live.replay(t) }, ico("play", 13), "Watch on store") : null,
      h("button", { class: "btn link small", title: "Read aloud", onclick: () => Voice.speak(t.text, true) }, ico("volume", 14), "Listen"),
      h("button", { class: "btn link small", title: "Copy answer", onclick: () => copyText(t.text) }, "Copy")));
  return h("div", { class: "msg bot" }, botAv(), content);
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(String(text).replace(/\*\*/g, "")); toast("Copied", "ok", 1500); } catch (_) { toast("Copy is not available here", "bad", 2000); }
}

// ================================================================== chat: rich blocks
const squash = (x) => String(x || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
function handoffNote(hf) {
  return h("div", { class: "handoff" },
    h("span", { class: "ho-av", style: `background:${hf.from.color || "#64748b"}` }, hf.from.icon || "🤖"), ico("chevronRight", 14),
    h("span", { class: "ho-av", style: `background:${hf.to.color || "#5b3df5"}` }, hf.to.icon || "🧭"),
    h("span", { class: "grow" }, h("b", {}, `${hf.from.name} handed this to ${hf.to.name}`), h("small", {}, hf.reason)));
}

function renderBlock(b, live, text) {
  switch (b.type) {
    case "products": return productsBlock(b);
    case "budget_gap": return budgetBoard(b,true);
    case "choice": return choicePanel(b);
    case "near_misses": return nearBlock(b);
    case "question": {
      // the answer text usually already asks the question: show only the quick replies then
      const said = squash(text).includes(squash(b.question).slice(0, 60)) || /\?\s*$/.test(String(text || "").trim());
      return h("div", { class: "bcard qcard" }, said ? null : h("div", { class: "q" }, b.question),
        h("div", { class: "row wrap" }, (b.options || []).map((o) => h("button", { class: "chip", onclick: () => ask(o) }, o))));
    }
    case "cart": return cartBlock(b.cart);
    case "recs": return recsBlock(b);
    case "budget": return budgetBlock(b);
    case "memory": return memoryBlock(b);
    case "negotiation": return negotiationView(b.log, b.savings);
    case "approval": return approvalBlock(b, live);
    case "order": return orderCard(b.order, { compact: true });
    case "orders": return h("div", { class: "stack" }, b.orders.map((o) => orderCard(o, { compact: true })));
    case "subscriptions": return h("div", { class: "bcard" }, b.subscriptions.map(subRow));
    case "runout": return runoutCard(b.items);
    case "reviews": return reviewsCard(b.product, b.reviews);
    case "compare": return h("div", { class: "bcard", style: "overflow-x:auto" }, compareTable(b.products));
    case "ticket": return h("div", { class: "bcard" }, h("div", { class: "head" }, h("span", {}, "🎫"), h("span", { class: "grow" }, "Support ticket " + b.ticket.id),
      h("span", { class: "badge " + (b.ticket.status === "escalated" ? "warn" : "ok") }, b.ticket.status === "escalated" ? "With a human specialist" : b.ticket.status)),
      h("div", { class: "small" }, b.ticket.resolution));
    case "return": return h("div", { class: "bcard" }, h("div", { class: "head" }, h("span", {}, "↩️"), h("span", { class: "grow" }, `Return ${b.return.rma} · order ${b.return.order_id}`),
      h("span", { class: "badge " + (b.return.return_status === "pending_review" ? "warn" : "ok") }, b.return.return_status.replace(/_/g, " "))),
      h("div", { class: "small" }, `Refund ${inr(b.return.refund_amount)} · ${b.return.next_steps}`), policyList(b.return.policy && b.return.policy.trace));
    default: return null;
  }
}

function nearBlock(b) {
  return h("div", { class: "stack" },
    h("div", { class: "near-head" }, ico("spark", 14), h("span", {}, b.note || "Closest options")),
    carousel(b.items || [], { misses: true }));
}

function productsBlock(b) {
  const c = b.constraints || {};
  const chips = [];
  if (c.subcategory) chips.push(SUB_LABEL[c.subcategory] || c.subcategory.replace(/_/g, " "));
  for (const [k, v] of Object.entries(c.required || {})) chips.push(v === true ? k.replace(/_/g, " ") : `${k.replace(/_/g, " ")}: ${v}`);
  const nice = (t) => /\d/.test(t) ? t.toUpperCase() : t[0].toUpperCase() + t.slice(1);
  if ((c.name_terms || []).length) chips.push(c.name_any ? c.name_terms.map(nice).join(" / ") : c.name_terms.map(nice).join(" "));
  for (const [k, v] of Object.entries(c.min || {})) chips.push(`${k.replace(/_/g, " ")} ≥ ${v}`);
  for (const [k, v] of Object.entries(c.max || {})) chips.push(`${k.replace(/_/g, " ")} ≤ ${v}`);
  if (c.max_price) chips.push(`≤ ${inr(c.max_price)}${c.quantity > 1 ? " for " + c.quantity : ""}`);
  if (c.rating_min) chips.push(`${c.rating_min}★+`);
  for (const x of c.brands_exclude || []) chips.push("not " + x);
  if (c.deliver_within_days) chips.push(`delivery ≤ ${c.deliver_within_days} day${c.deliver_within_days > 1 ? "s" : ""}`);
  for (const it of b.items || []) S.subInfo[it.sku] = { sub: it.subcategory };
  return h("div", { class: "stack" },
    chips.length ? h("div", { class: "understood" }, h("span", {}, "Understood:"), chips.map((x) => h("span", { class: "tagchip" }, x))) : null,
    b.relaxed ? h("div", { class: "near-head" }, ico("spark", 14), h("span", {}, b.relaxed)) : null,
    carousel(b.items || [], { compliance: true }),
    b.rejected && b.rejected.length ? h("div", { class: "verifier" }, `🛡️ The verifier removed ${b.rejected.length} suggestion${b.rejected.length > 1 ? "s" : ""} that broke your requirements: ` +
      b.rejected.map((r) => `${r.sku} (${r.reason})`).join("; ")) : null);
}

function reviewsCard(p, r) {
  S.subInfo[p.sku] = { sub: p.subcategory };
  const split = Object.entries(r.star_split_pct).sort((a, b) => Number(b[0]) - Number(a[0]));
  const bars = split.map(([k, v]) => h("div", { class: "rv-bar" }, h("span", {}, `${k} ★`),
    h("div", { class: "track" }, h("span", { style: `width:${v}%` })), h("span", { class: "muted" }, `${v}%`)));
  const themes = (list, cls) => list.length ? h("div", { class: "rv-themes" }, list.map((x) => h("span", { class: "theme " + cls },
    ico(cls === "pos" ? "check" : "close", 12), h("span", {}, x.theme), h("b", {}, `${x.mentioned_by_pct}%`)))) : h("div", { class: "tiny muted" }, "Nothing stands out.");
  const avg = Number(r.average_rating);
  return h("div", { class: "bcard rv-card" },
    h("div", { class: "head" }, h("span", { class: "rv-thumb " + tint(p.subcategory) }, pimage(p)),
      h("span", { class: "grow rv-title" }, h("div", {}, p.name), h("div", { class: "small muted" }, `${Number(r.review_count).toLocaleString("en-IN")} ratings` + (r.written_reviews !== undefined ? ` · ${r.written_reviews} written reviews read` : "")))),
    h("div", { class: "rv-grid" },
      h("div", { class: "rv-score" }, h("b", {}, avg.toFixed(1)), h("span", { class: "rv-stars" }, "★".repeat(Math.round(avg)) + "☆".repeat(5 - Math.round(avg))),
        h("small", {}, `${split[0] ? split[0][1] : 0}% gave 5 stars`)),
      h("div", { class: "rv-bars" }, bars)),
    h("div", { class: "rv-cols" },
      h("div", {}, h("div", { class: "rv-h" }, "What buyers like"), themes(r.liked, "pos")),
      h("div", {}, h("div", { class: "rv-h" }, "What buyers dislike"), themes(r.disliked, "neg"))),
    (r.highlights || []).length ? h("div", { class: "rv-quotes" }, (r.highlights || []).slice(0, 3).map((q) => h("div", { class: "rv-quote" },
      h("div", {}, q.stars ? h("span", { class: "rv-stars" }, "★".repeat(q.stars) + "☆".repeat(5 - q.stars)) : null, " ", h("b", {}, q.title || "")),
      h("div", { class: "small" }, String(q.text).slice(0, 260) + (String(q.text).length > 260 ? "…" : "")),
      h("div", { class: "tiny muted" }, `${q.author}${q.date ? " · " + fmtDate(q.date) : ""} · Verified purchase`)))) : null,
    h("div", { class: "rv-foot" }, h("span", { class: "tiny muted" }, r.note || ""),
      h("div", { class: "row" }, qtySlot(p), h("button", { class: "btn sm buy", onclick: () => buyNow(p) }, "Buy now"))));
}

function compareTable(full) {
  const keys = [...new Set(full.flatMap((p) => Object.keys(p.attributes || {})))];
  const minPrice = Math.min(...full.map((p) => p.price));
  const maxRating = Math.max(...full.map((p) => p.rating));
  const fastest = Math.min(...full.filter((p) => p.in_stock).map((p) => p.delivery_days ?? 99));
  const row = (label, fn) => h("tr", {}, h("th", {}, label), full.map((p) => h("td", {}, fn(p))));
  return h("table", { class: "compare-table" },
    h("tr", {}, h("th", {}), full.map((p) => h("td", {}, h("div", { class: "cmp-img " + tint(p.subcategory) }, pimage(p)),
      h("button", { class: "ptitle", style: "min-height:0", onclick: () => openProduct(p.sku) }, p.name)))),
    row("Price", (p) => h("span", { class: p.price === minPrice ? "best" : "" }, inr(p.price) + (p.price === minPrice ? " · lowest" : ""))),
    row("Rating", (p) => h("span", { class: p.rating === maxRating ? "best" : "" }, `${p.rating} ★ (${Number(p.reviews).toLocaleString("en-IN")})`)),
    row("Delivery", (p) => p.in_stock ? h("span", { class: (p.delivery_days ?? 99) === fastest ? "best" : "" }, fmtDate(p.delivery_eta)) : "Unavailable"),
    row("Returns", (p) => `${p.return_days} days`),
    row("Warranty", (p) => p.warranty_months ? `${p.warranty_months} months` : "–"),
    keys.map((k) => row(k.replace(/_/g, " "), (p) => attrText((p.attributes || {})[k]))),
    h("tr", {}, h("th", {}), full.map((p) => h("td", {}, h("div", { class: "row" }, h("button", { class: "btn sm cart", onclick: () => addToCart(p.sku, p.name) }, "Add"),
      h("button", { class: "btn sm buy", onclick: () => buyNow(p) }, "Buy"))))));
}

function cartBlock(cart) {
  if (!cart || !cart.items || !cart.items.length) return null;
  return h("div", { class: "bcard" },
    h("div", { class: "head" }, h("span", {}, "🛒"), h("span", { class: "grow" }, `Cart · ${cart.item_count} item${cart.item_count > 1 ? "s" : ""}`), h("b", {}, inr(cart.total))),
    h("div", { class: "row wrap", style: "gap:8px" }, cart.items.map((i) => h("div", { class: "row small", style: "gap:6px" }, thumb(i.sku, i.emoji, "xs"), `${i.name} ×${i.qty}`))),
    cart.discount ? h("div", { class: "small good" }, `You save ${inr(cart.discount)}` + (cart.coupon ? ` (coupon ${cart.coupon.code})` : "") + (cart.negotiated ? " incl. negotiated discount" : "")) : null,
    h("div", { class: "row end" }, h("button", { class: "btn sm", onclick: openCart }, "View cart"), h("button", { class: "btn sm buy", onclick: () => ask("Checkout my cart") }, "Checkout")));
}

function approvalBlock(b, live) {
  if (b.kind === "subscription") {
    const s = b.subscription;
    return h("div", { class: "bcard" }, h("div", { class: "head" }, h("span", {}, "🔁"), h("span", { class: "grow" }, "Standing order waiting for your authorisation"), h("span", { class: "badge ai" }, "Trusted Surface")),
      h("div", { class: "small" }, `${s.name} ×${s.qty} every ${s.interval_days} days · up to ${inr(s.max_amount)} per delivery · max ${s.max_occurrences} deliveries`),
      h("div", { class: "row end" }, h("button", { class: "btn sm primary", onclick: () => openSubscriptionApproval(b) }, "Review & authorise")));
  }
  const c = b.checkout;
  return h("div", { class: "bcard" },
    h("div", { class: "head" }, h("span", {}, "🛡️"), h("span", { class: "grow" }, "Order waiting for your approval"), h("b", {}, inr(c.total))),
    h("div", { class: "small muted" }, `${c.items.length} item${c.items.length > 1 ? "s" : ""} · deliver to ${c.shipping.label}, ${c.shipping.city} by ${fmtDate(c.shipping.eta)} · ${c.payment_method.label}`),
    h("div", { class: "row end" }, h("button", { class: "btn sm buy", onclick: () => (live ? openApproval(b) : openApprovalById(c.checkout_id)) }, "Review & approve")));
}

function policyList(trace) {
  const icon = { ALLOW: "✓", REQUIRE_APPROVAL: "✋", REQUIRE_STEP_UP: "🔐", REQUIRE_KYC: "🪪", ESCALATE: "👤", DENY: "⛔" };
  if (!trace || !trace.length) return null;
  return h("ul", { class: "policy" }, trace.map((t) => h("li", { class: t.outcome.toLowerCase() }, h("span", {}, icon[t.outcome] || "•"), h("span", {}, t.message), h("code", {}, t.rule))));
}

// ================================================================== orders
const STEPS = ["Ordered", "Shipped", "Out for delivery", "Delivered"];
function stepIndex(status) {
  return { delivered: 3, out_for_delivery: 2, in_transit: 1, shipped: 1, delayed: 1, packed: 0, placed: 0, confirmed: 0, processing: 0 }[status] ?? 0;
}

function orderHeadline(o) {
  if (o.status === "delivered") return h("div", { class: "order-status done" }, `Delivered ${fmtDate(o.eta)}`);
  if (o.status === "cancelled") return h("div", { class: "order-status cancel" }, "Cancelled");
  if (o.status === "refunded" || o.status === "returned") return h("div", { class: "order-status cancel" }, o.status_label || "Refunded");
  if (o.status === "delayed") return h("div", { class: "order-status delayed" }, `Delayed · now arriving ${fmtDate(o.eta)}`);
  if (o.status === "out_for_delivery") return h("div", { class: "order-status done" }, "Out for delivery · arriving today");
  return h("div", { class: "order-status" }, `Arriving ${fmtDate(o.eta)}`);
}

function stepper(o) {
  if (["cancelled", "refunded", "returned"].includes(o.status)) return null;
  const idx = stepIndex(o.status);
  return h("div", { class: "stepper" + (o.status === "delayed" ? " delayed" : "") },
    STEPS.map((s, i) => h("div", { class: "s" + (i <= idx ? " done" : "") + (i === idx ? " cur" : "") }, s)));
}

function orderActions(o) {
  const acts = [];
  if (!["delivered", "cancelled", "refunded", "returned"].includes(o.status)) acts.push(h("button", { class: "btn cart block", onclick: () => ask(`track ${o.order_id}`) }, "Track package"));
  if (o.status === "delivered") {
    acts.push(h("button", { class: "btn block", onclick: () => ask(`return ${o.order_id}`) }, "Return or replace items"));
    acts.push(h("button", { class: "btn block", onclick: () => ask(`My order ${o.order_id} arrived damaged`) }, "Report a damaged item"));
  }
  if (["placed", "confirmed", "processing", "packed"].includes(o.status)) acts.push(h("button", { class: "btn block", onclick: () => ask(`cancel ${o.order_id}`) }, "Cancel order"));
  if (o.status === "delayed") acts.push(h("button", { class: "btn block", onclick: () => ask(`Why is order ${o.order_id} delayed?`) }, "Why is it late?"));
  acts.push(h("button", { class: "btn buy block", onclick: () => ask(`reorder ${o.order_id}`) }, "Buy it again"));
  return acts;
}

function orderCard(o, opts = {}) {
  const items = o.line_items ? o.line_items.map((i) => ({ sku: i.sku, emoji: i.emoji, name: `${i.name}`, qty: i.qty, sub: i.subcategory }))
    : (o.items || []).map((s, k) => { const m = String(s).match(/^(\S+)\s+(.*?)\s+x(\d+)$/u); const t = (o.thumbs || [])[k] || {};
      return m ? { sku: t.sku, emoji: m[1], name: m[2], qty: Number(m[3]) } : { sku: t.sku, emoji: "📦", name: s, qty: 1 }; });
  for (const t of o.thumbs || []) if (t.sku) S.subInfo[t.sku] = Object.assign(S.subInfo[t.sku] || {}, { image: t.image, emoji: t.emoji, name: t.name });
  const timeline = h("div", {});
  const showTimeline = async () => {
    try {
      const d = o.timeline ? o : await call(`/api/orders/${o.order_id}`);
      timeline.replaceChildren(h("div", { class: "small muted", style: "margin-top:8px" }, `${d.carrier || ""} ${d.tracking_number || ""}`),
        h("ol", { class: "timeline" }, (d.timeline || []).map((t) => h("li", { class: /delay/i.test(t.status) ? "warn" : "" },
          h("b", {}, t.status), h("span", { class: "small muted" }, ` · ${t.at}`), t.note ? h("div", { class: "small" }, t.note) : null))));
    } catch (e) { timeline.replaceChildren(h("div", { class: "err" }, e.message)); }
  };
  const body = h("div", {},
    orderHeadline(o),
    o.delayed ? h("div", { class: "warnbox" }, `⚠️ ${o.delay_reason}. Originally due ${fmtDate(o.original_eta)}.`) : null,
    stepper(o),
    h("div", { class: "order-items" }, items.map((i) => h("div", { class: "order-item" }, i.sku ? thumb(i.sku, i.emoji) : h("div", { class: "thumb " + tint(i.sub) }, i.emoji),
      h("div", {}, i.sku ? h("button", { class: "ptitle", style: "min-height:0", onclick: () => openProduct(i.sku) }, i.name) : h("div", {}, i.name), h("div", { class: "small muted" }, `Qty ${i.qty}`))))),
    opts.compact || S.openTimelines.has(o.order_id) ? null : h("button", { class: "btn link small", style: "margin-top:8px",
      onclick: (e) => { e.target.remove(); S.openTimelines.add(o.order_id); showTimeline(); } }, "Show tracking details ›"),
    timeline);
  if ((opts.compact && o.timeline) || (!opts.compact && S.openTimelines.has(o.order_id))) showTimeline();
  return h("div", { class: "order-card", "data-order": o.order_id },
    h("div", { class: "order-head" },
      h("div", {}, "ORDER PLACED", h("b", {}, fmtDate(o.placed_at))),
      h("div", {}, "TOTAL", h("b", {}, inr(o.total))),
      o.ship_to ? h("div", {}, "SHIP TO", h("b", {}, o.ship_to)) : null,
      o.source === "replenishment" ? h("div", {}, "TYPE", h("b", {}, "🔁 Auto-refill")) : null,
      o.pay_on_delivery ? h("div", {}, "PAYMENT", h("b", {}, ["delivered", "cancelled", "refunded"].includes(o.status) ? "Pay on Delivery" : `💵 ${inr(o.total)} due on delivery`)) : null,
      h("div", { class: "oid" }, "ORDER #", h("b", {}, o.order_id))),
    h("div", { class: "order-body", style: opts.compact ? "grid-template-columns:1fr" : "" }, body, opts.compact ? null : h("div", { class: "order-actions" }, orderActions(o))));
}

async function showOrders(opts = {}) {
  const main = $("main");
  if (!opts.soft) main.replaceChildren(h("div", { class: "page" }, h("div", { class: "thinking" }, h("span", { class: "spinner" }), "Loading your orders…")));
  let orders = [];
  try { orders = (await call("/api/orders")).orders; } catch (e) { if (!opts.soft) main.replaceChildren(h("div", { class: "page err" }, e.message)); return; }
  if (opts.soft && !(location.hash || "").startsWith("#/orders")) return;   // the shopper moved on meanwhile
  // Orders whose status changed since the last draw get a highlight, so agent actions are easy to spot.
  const before = S.orderStatus || {};
  S.orderStatus = Object.fromEntries(orders.map((o) => [o.order_id, o.status]));
  const changed = new Set(opts.soft ? orders.filter((o) => before[o.order_id] !== o.status).map((o) => o.order_id) : []);
  S.ordersTab = opts.soft ? (S.ordersTab || "all") : "all";
  const list = h("div", {});
  const tabs = h("div", { class: "tabs" });
  const groups = { all: () => true, open: (o) => !["delivered", "cancelled", "refunded", "returned"].includes(o.status), delivered: (o) => o.status === "delivered",
    cancelled: (o) => ["cancelled", "refunded", "returned"].includes(o.status) };
  const labels = { all: "All orders", open: "Not yet delivered", delivered: "Delivered", cancelled: "Cancelled & refunded" };
  const render = () => {
    tabs.replaceChildren(...Object.keys(groups).map((k) => h("button", { class: k === S.ordersTab ? "on" : "", onclick: () => { S.ordersTab = k; render(); } },
      `${labels[k]} (${orders.filter(groups[k]).length})`)));
    const shown = orders.filter(groups[S.ordersTab]);
    list.replaceChildren(...(shown.length ? shown.map((o) => {
      const card = orderCard(o);
      if (changed.has(o.order_id)) { card.classList.add("flash"); card.querySelector(".order-head").append(h("span", { class: "upd-pill" }, ico("refresh", 13), "Updated just now")); }
      return card;
    }) : [h("div", { class: "empty" }, h("div", { class: "big" }, "📦"), "Nothing here.")]));
  };
  const y = window.scrollY, my = main.scrollTop;
  main.replaceChildren(h("div", { class: "page", style: "max-width:1040px" },
    h("div", { class: "row between wrap" }, h("div", {}, h("h1", { class: "page-title" }, "Your orders ", liveBadge()),
      h("p", { class: "page-sub" }, "Every action here is carried out by the Post-purchase Agent, so it shows up in your chat with a full activity log.")),
      h("button", { class: "btn ai", onclick: () => ask("When will my orders arrive?") }, "✨ Ask about my orders")),
    tabs, list));
  render();
  if (opts.soft) { window.scrollTo(0, y); main.scrollTop = my; }
}

// A small "Live" badge: the page re-syncs every second, so agent actions show up without a refresh.
function liveBadge() {
  return h("span", { class: "live-badge", title: "This page updates every second" }, h("i", {}), "Live");
}

// ================================================================== subscriptions
function subRow(s) {
  return h("div", { class: "sub-card" },
    thumb(s.sku, emojiOfSku(s.sku)),
    h("div", {}, h("b", {}, s.name), h("div", { class: "small muted" }, `Qty ${s.qty} · every ${s.interval_days} days · next delivery ${fmtDate(s.next_date)}`),
      h("div", { class: "small" }, `Up to ${inr(s.max_amount)} per delivery · ${s.occurrences || 0}/${s.max_occurrences} deliveries used · `,
        s.authorized ? h("span", { class: "good" }, "🔏 Open mandate signed") : h("span", { class: "bad" }, "Waiting for your authorisation"))),
    h("div", { class: "stack", style: "align-items:flex-end" },
      h("span", { class: "badge " + (s.status === "active" ? "ok" : "muted") }, s.status.replace(/_/g, " ")),
      h("div", { class: "row" },
        s.status === "active" ? h("button", { class: "btn sm", onclick: () => agentAction(`skip ${s.id}`) }, "Skip next") : null,
        s.status === "paused" ? h("button", { class: "btn sm", onclick: () => agentAction(`resume ${s.id}`) }, "Resume")
          : s.status === "active" ? h("button", { class: "btn sm", onclick: () => agentAction(`pause ${s.id}`) }, "Pause") : null)));
}

const SKU_PREFIX = {};
function subOfSku(sku) {
  if (!Object.keys(SKU_PREFIX).length && S.store) for (const r of S.store.rows) for (const p of r.items) SKU_PREFIX[p.sku.split("-")[0]] = { sub: p.subcategory, emoji: p.emoji };
  return (SKU_PREFIX[String(sku).split("-")[0]] || {}).sub;
}
function emojiOfSku(sku) { subOfSku(sku); return (SKU_PREFIX[String(sku).split("-")[0]] || {}).emoji || "🔁"; }

function runoutCard(items) {
  return h("div", { class: "bcard" }, h("div", { class: "head" }, h("span", {}, "🔮"), h("span", { class: "grow" }, "When will you run out?")),
    (items || []).map((i) => {
      const pctLeft = Math.max(4, Math.min(100, (i.days_left / 30) * 100));
      return h("div", { class: "runout-item" },
        h("div", { class: "row between" }, h("span", { class: "small" }, h("b", {}, i.name)), h("span", { class: "small " + (i.running_low ? "bad" : "muted") }, `${i.days_left} days left`)),
        h("div", { class: "bar" }, h("span", { style: `width:${pctLeft}%`, class: i.running_low ? "low" : i.days_left <= 10 ? "mid" : "" })),
        h("div", { class: "row between" }, h("span", { class: "tiny muted" }, i.covered_by_subscription ? `Refill scheduled ${fmtDate(i.next_delivery)}` : "No refill scheduled"),
          !i.covered_by_subscription ? h("button", { class: "btn sm", onclick: () => agentAction(`Set up a refill of ${i.sku} every 30 days`) }, "🔁 Subscribe") : null));
    }));
}

async function showSubscriptions(opts = {}) {
  const main = $("main");
  const y = window.scrollY, my = main.scrollTop;
  if (!opts.soft) main.replaceChildren(h("div", { class: "page" }, h("div", { class: "thinking" }, h("span", { class: "spinner" }), "Loading…")));
  let subs = [];
  let store = S.store;
  try {
    [subs, store] = await Promise.all([call("/api/subscriptions").then((r) => r.subscriptions), call("/api/storefront")]);
    S.store = store;
  $("search-input").placeholder = "Search " + store.product_count.toLocaleString("en-IN") + " products";
  } catch (e) { main.replaceChildren(h("div", { class: "page err" }, e.message)); return; }
  main.replaceChildren(h("div", { class: "page", style: "max-width:1120px" },
    h("h1", { class: "page-title" }, "Subscribe & Save ", liveBadge()),
    h("p", { class: "page-sub" }, "Refills run on an open mandate you sign once: this item, this price cap, this schedule. The Replenishment Agent can't order anything outside it."),
    h("div", { class: "two-col" },
      h("div", { class: "panel" }, h("div", { class: "section-head" }, h("h2", {}, "Your subscriptions"), h("span", { class: "small muted" }, `${subs.length} active or paused`)),
        subs.length ? subs.map(subRow) : h("div", { class: "empty" }, "No subscriptions yet. Ask the agent to set up a refill.")),
      h("div", { class: "stack" }, runoutCard(store.runout),
        h("div", { class: "panel small" }, h("b", {}, "How auto-refill stays safe"),
          h("ul", { style: "margin:6px 0 0;padding-left:18px" },
            h("li", {}, "You sign an open mandate (Ed25519) with a price cap and maximum number of deliveries."),
            h("li", {}, "Each refill is a separate agent-signed checkout, checked against your mandate and spending rules."),
            h("li", {}, `Refills above ${inr((S.profile.guardrails || {}).auto_approve_replenishment_max)} still come to you for approval.`)))))));
  if (opts.soft) { window.scrollTo(0, y); main.scrollTop = my; }
}

// ================================================================== spending controls
function showControls() {
  const g = S.profile.guardrails || {};
  const field = (key, label, hint) => h("label", { class: "field" }, h("span", {}, label), h("input", { type: "number", name: key, value: g[key] ?? "", min: "0", step: "100" }), h("small", {}, hint));
  const cats = S.store.categories.map((c) => c.id);
  const form = h("form", { class: "panel stack" },
    h("div", { class: "form-grid" },
      field("per_order_limit", "Per-order limit (₹)", "Orders above this are blocked."),
      field("monthly_limit", "Monthly limit (₹)", "Total agent-assisted spend per month."),
      field("step_up_threshold", "Ask for a passcode above (₹)", "Bigger orders need a one-time passcode."),
      field("auto_approve_replenishment_max", "Auto-approve refills up to (₹)", "Larger refills wait for you.")),
    h("div", {}, h("b", {}, "Categories my agent may not buy"),
      h("div", { class: "cats", style: "margin-top:8px" }, cats.map((c) => h("label", {}, h("input", { type: "checkbox", value: c, checked: (g.blocked_categories || []).includes(c) }),
        (S.store.categories.find((x) => x.id === c) || {}).label || c)))),
    h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit" }, "Save spending controls")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = {};
    for (const inp of form.querySelectorAll("input[type=number]")) body[inp.name] = Number(inp.value);
    body.blocked_categories = [...form.querySelectorAll(".cats input:checked")].map((x) => x.value);
    try {
      const res = await call("/api/guardrails", { method: "PUT", body });
      S.profile.guardrails = res.guardrails;
      toast("✓ Spending controls saved. The change is in the audit log.", "ok");
      S.lastRoute = null; route();
    } catch (err) { toast(err.message, "bad"); }
  });
  const steps = [["⛔", "Deny"], ["👤", "Escalate to a human"], ["🪪", "Require KYC"], ["🔐", "Require passcode"], ["✋", "Require your approval"], ["✓", "Allow"]];
  $("main").replaceChildren(h("div", { class: "page", style: "max-width:1040px" },
    h("h1", { class: "page-title" }, "Spending controls"),
    h("p", { class: "page-sub" }, "Your agent's rules. The Guardian applies them in code on every checkout. Nothing in a chat message can switch them off."),
    h("div", { class: "two-col" }, form,
      h("div", { class: "stack" },
        h("div", { class: "panel" }, h("b", {}, "Your identity"), h("dl", { class: "kv", style: "margin-top:8px" },
          h("dt", {}, "KYC"), h("dd", {}, S.profile.kyc_verified ? "✓ Verified" : "Not verified (high-value orders are blocked)"),
          h("dt", {}, "Member tier"), h("dd", {}, (S.profile.loyalty_tier || "").toUpperCase()),
          h("dt", {}, "Payment methods"), h("dd", {}, (S.profile.payment_methods || []).map((p) => p.label).join(", ")))),
        h("div", { class: "panel" }, h("b", {}, "How the Guardian decides"),
          h("p", { class: "small muted", style: "margin:6px 0" }, "Every rule is checked and the strictest outcome wins:"),
          h("div", { class: "precedence" }, steps.flatMap(([i, l], k) => [h("span", { class: "badge " + (k < 3 ? "bad" : k < 5 ? "ai" : "ok") }, `${i} ${l}`), k < steps.length - 1 ? h("span", { class: "muted" }, "›") : null])))))));
}

// ================================================================== connectors & agents
function showConnectors() {
  const conns = S.connectors.connectors;
  const agentInfo = {
    search: ["🔎", "Search Agent", "Turns your request into hard constraints and returns only products that meet all of them."],
    cart: ["🛒", "Cart Agent", "Adds items, applies the best coupon and negotiates with the merchant's agent."],
    checkout: ["💳", "Checkout Agent", "Asks the merchant for a signed checkout and hands it to you for approval."],
    post_purchase: ["📦", "Post-purchase Agent", "Tracking, cancellations, returns, support tickets and refills."],
  };
  const grid = h("div", { class: "conn-grid" }, conns.map((c) => {
    const on = !S.disabled.has(c.id);
    const input = h("input", { type: "checkbox", checked: on, "aria-label": `${c.name} connector` });
    input.addEventListener("change", () => {
      input.checked ? S.disabled.delete(c.id) : S.disabled.add(c.id);
      local.set("disabled", [...S.disabled]);
      renderConnCount();
      toast(input.checked ? `${c.name} connected` : `${c.name} switched off. The agent can no longer use its tools.`, input.checked ? "ok" : "info", 3000);
      S.lastRoute = null; route();
    });
    return h("div", { class: "conn" + (on ? "" : " off") },
      h("div", { class: "conn-top" }, h("div", { class: "conn-ico" }, c.icon),
        h("div", { class: "grow" }, h("b", {}, c.name), h("div", { class: "tiny muted" }, c.provider)),
        h("label", { class: "switch", title: on ? "Connected" : "Off" }, input, h("span", { class: "track" }))),
      h("div", { class: "small" }, c.description),
      h("details", {}, h("summary", { class: "small muted" }, `${c.tools.length} MCP tool${c.tools.length > 1 ? "s" : ""} · ${on ? "connected" : "off"}`),
        h("ul", { class: "tool-list", style: "margin-top:8px" }, c.tools.map((t) => h("li", {},
          h("span", { class: "badge " + (t.read_only ? "info" : "warn"), title: t.read_only ? "Reads data only" : "Changes data" }, t.read_only ? "read" : "write"),
          h("span", {}, h("code", {}, t.name), h("div", { class: "tiny muted" }, t.description.slice(0, 120))),
          h("span", { class: "tiny muted" }, (t.agents || []).map((a) => (agentInfo[a] || [a])[0]).join(" ")))))));
  }));
  $("main").replaceChildren(h("div", { class: "page" },
    h("h1", { class: "page-title" }, "Connectors & agents"),
    h("p", { class: "page-sub" }, "Like apps in ChatGPT: choose what your shopping agent can reach. A connector you switch off is removed at the tool gateway for your chats, not just hidden from view."),
    grid,
    h("h2", { style: "margin:24px 0 10px;font-size:19px" }, "Agents working for you"),
    h("div", { class: "agent-grid" },
      h("div", { class: "agent" }, h("span", { class: "em" }, "🧭"), h("b", {}, "Orchestrator"), h("span", { class: "small muted" }, "Plans each request and hands it to the right specialist. It has no tools of its own.")),
      S.connectors.agents.map((a) => { const [em, name, desc] = agentInfo[a.id] || ["🤖", a.id, ""]; return h("div", { class: "agent" }, h("span", { class: "em" }, em), h("b", {}, name),
        h("span", { class: "small muted" }, desc), h("span", { class: "tiny" }, `May call ${a.tools.length} tools (least privilege)`)); }),
      h("div", { class: "agent" }, h("span", { class: "em" }, "🛡️"), h("b", {}, "Guardian"), h("span", { class: "small muted" }, "Deterministic policy engine. It checks limits, identity and consent, and can't be talked out of a rule."))),
    h("h2", { style: "margin:24px 0 10px;font-size:19px" }, "Agent-ready store (for other AI agents)"),
    h("div", { class: "dev-links" },
      [["MCP server (JSON-RPC 2.0)", "POST /mcp", null], ["Agent manifest", "/.well-known/agent-commerce.json", "/.well-known/agent-commerce.json"],
        ["Product feed (schema.org JSON-LD)", "/feeds/products.jsonld", "/feeds/products.jsonld"], ["Mandate signing keys (JWKS)", "/.well-known/jwks.json", "/.well-known/jwks.json"],
        ["OpenAPI", "/api/openapi.json", "/api/openapi.json"]].map(([t, c, href]) =>
        href ? h("a", { href, target: "_blank", rel: "noopener" }, h("b", { class: "small" }, t), h("code", {}, c)) : h("div", { class: "static" }, h("b", { class: "small" }, t), h("code", {}, c))))));
}

// ================================================================== account, addresses, wishlist
function renderDeliverTo() {
  const p = S.profile;
  const addr = (p.addresses || []).find((a) => a.default) || (p.addresses || [])[0];
  $("deliver-who").textContent = "Deliver to " + first(p.name);
  $("deliver-where").textContent = addr ? `${addr.city} ${addr.pincode}` : "Add address";
}

async function reloadProfile() {
  S.profile = await call("/api/me");
  renderDeliverTo();
}

function showAccount() {
  const p = S.profile;
  const tile = (href, icon, title, sub) => h("a", { class: "acct-tile", href }, h("span", { class: "big" }, icon), h("div", {}, h("b", {}, title), h("div", { class: "small muted" }, sub)));
  $("main").replaceChildren(h("div", { class: "page", style: "max-width:1040px" },
    h("h1", { class: "page-title" }, "Your account"),
    h("div", { class: "row", style: "gap:12px;margin-bottom:12px" }, h("span", { class: "avatar " + avClass(p.id) }, p.avatar),
      h("div", {}, h("b", {}, p.name), h("div", { class: "small muted" }, `${(p.loyalty_tier || "").toUpperCase()} member · KYC ${p.kyc_verified ? "verified ✓" : "not verified"}`))),
    h("div", { class: "acct-grid" },
      tile("#/orders", "📦", "Your orders", "Track, return, cancel or buy again"),
      tile("#/addresses", "📍", "Your addresses", "Add, edit or remove delivery addresses"),
      tile("#/wishlist", "♥", "Your wishlist", `${S.wish.length} saved item${S.wish.length === 1 ? "" : "s"}`),
      tile("#/subscriptions", "🔁", "Subscribe & Save", "Refills and standing orders"),
      tile("#/controls", "🛡️", "Spending controls", "Limits, passcodes and blocked categories"),
      tile("#/connectors", "🔌", "Connectors & agents", "Choose what your agent may do"),
      tile("#/memory", "🧠", "Pilot's memory", `${(p.memory || []).length || "No"} saved preference${(p.memory || []).length === 1 ? "" : "s"} · brands, sizes, reviews`),
      h("div", { class: "acct-tile" }, h("span", { class: "big" }, "💳"), h("div", {}, h("b", {}, "Payment options"),
        h("div", { class: "small muted" }, (p.payment_methods || []).map((m) => m.label + (m.default ? " (default)" : "")).join(" · ")))),
      h("button", { class: "acct-tile", onclick: () => Live.enable(true) }, h("span", { class: "big" }, "🧭"), h("div", {}, h("b", {}, "Live agent mode"),
        h("div", { class: "small muted" }, "Watch the agent shop on the store, step by step"))))));
}

async function showAddresses() {
  const main = $("main");
  let list = [];
  try { list = (await call("/api/addresses")).addresses; } catch (e) { main.replaceChildren(h("div", { class: "page err" }, e.message)); return; }
  main.replaceChildren(h("div", { class: "page", style: "max-width:1040px" },
    h("div", { class: "crumbs small" }, h("a", { href: "#/account" }, "Your account"), " › ", h("b", {}, "Your addresses")),
    h("h1", { class: "page-title" }, "Your addresses"),
    h("div", { class: "addr-grid" },
      h("button", { class: "addr-card add", onclick: () => openAddressForm(null, () => { S.lastRoute = null; route(); }) }, h("span", { class: "plus" }, "+"), h("b", {}, "Add address")),
      list.map((a) => h("div", { class: "addr-card" + (a.default ? " def" : "") },
        a.default ? h("div", { class: "def-tag" }, "Default") : null,
        h("b", {}, a.name), h("span", { class: "badge muted", style: "align-self:flex-start" }, a.label),
        h("div", { class: "small" }, a.line1), a.line2 ? h("div", { class: "small" }, a.line2) : null,
        a.landmark ? h("div", { class: "small muted" }, "Near " + a.landmark) : null,
        h("div", { class: "small" }, `${a.city}${a.state ? ", " + a.state : ""} ${a.pincode}`),
        h("div", { class: "small muted" }, "Phone: " + a.phone),
        a.used_before ? null : h("div", { class: "tiny warn-text" }, "🔐 New address: the first order here needs a passcode"),
        h("div", { class: "row addr-acts" },
          h("button", { class: "btn link small", onclick: () => openAddressForm(a, () => { S.lastRoute = null; route(); }) }, "Edit"),
          h("span", { class: "muted" }, "|"),
          h("button", { class: "btn link small", onclick: () => deleteAddress(a) }, "Remove"),
          a.default ? null : [h("span", { class: "muted" }, "|"), h("button", { class: "btn link small", onclick: () => makeDefault(a.id) }, "Set as default")]))))));
}

async function deleteAddress(a) {
  if (!confirm(`Remove the address "${a.label}: ${a.line1}"?`)) return;
  try { await call(`/api/addresses/${a.id}`, { method: "DELETE" }); toast("Address removed", "info", 2000); await afterAddressChange(); } catch (e) { toast(e.message, "bad"); }
}

async function makeDefault(id) {
  try { await call(`/api/addresses/${id}/default`, { method: "POST" }); toast("Default delivery address updated. Delivery dates now use this PIN code.", "ok", 3000); await afterAddressChange(); } catch (e) { toast(e.message, "bad"); }
}

async function afterAddressChange() {
  await reloadProfile();
  try { S.store = await call("/api/storefront"); } catch (_) {}
  S.lastRoute = null;
  route();
}

const STATES = ["Andhra Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand",
  "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Tamil Nadu", "Telangana", "Uttar Pradesh",
  "Uttarakhand", "West Bengal", "Jammu & Kashmir"];
const PIN_HINT = { "560": ["Bengaluru", "Karnataka"], "400": ["Mumbai", "Maharashtra"], "600": ["Chennai", "Tamil Nadu"], "500": ["Hyderabad", "Telangana"],
  "110": ["New Delhi", "Delhi"], "411": ["Pune", "Maharashtra"], "380": ["Ahmedabad", "Gujarat"], "700": ["Kolkata", "West Bengal"],
  "122": ["Gurugram", "Haryana"], "201": ["Noida", "Uttar Pradesh"], "682": ["Kochi", "Kerala"], "302": ["Jaipur", "Rajasthan"] };

function openAddressForm(a, done) {
  a = a || {};
  const f = {};
  const field = (key, label, attrs = {}) => {
    f[key] = h("input", Object.assign({ value: a[key] || "", "aria-label": label }, attrs));
    return h("label", { class: "ff" + (attrs.half ? " half" : "") }, h("span", {}, label), f[key]);
  };
  f.state = h("select", { "aria-label": "State" }, h("option", { value: "" }, "Choose a state"), STATES.map((st) => h("option", { value: st, selected: st === a.state }, st)));
  let label = a.label || "Home";
  const labels = h("div", { class: "row" }, ["Home", "Work", "Other"].map((l) => h("button", { type: "button", class: "chip" + (l === label ? " on" : ""),
    onclick: (e) => { label = l; labels.querySelectorAll(".chip").forEach((c) => c.classList.toggle("on", c === e.currentTarget)); } }, l)));
  const def = h("input", { type: "checkbox", checked: !!a.default });
  const err = h("div", { class: "err" });
  const save = h("button", { class: "btn buy lg", type: "submit" }, a.id ? "Save changes" : "Add address");
  const form = h("form", { class: "addr-form" },
    field("name", "Full name", { autocomplete: "name", value: a.name || (a.id ? "" : S.profile.name) }),
    field("phone", "Mobile number", { inputmode: "tel", autocomplete: "tel", placeholder: "10-digit mobile number" }),
    field("pincode", "PIN code", { inputmode: "numeric", maxlength: "6", placeholder: "6 digits", autocomplete: "postal-code" }),
    field("line1", "Flat, house no., building, apartment", { autocomplete: "address-line1" }),
    field("line2", "Area, street, sector, village", { autocomplete: "address-line2" }),
    field("landmark", "Landmark", { placeholder: "E.g. near Apollo Hospital" }),
    h("div", { class: "row", style: "gap:10px" }, field("city", "Town / city", { autocomplete: "address-level2" }), h("label", { class: "ff" }, h("span", {}, "State"), f.state)),
    h("div", { class: "ff" }, h("span", {}, "Address type"), labels),
    h("label", { class: "row small" }, def, "Make this my default address"),
    h("div", { class: "tiny muted" }, "🔐 For your safety, the first order to a new or changed address needs a one-time passcode."),
    err,
    h("div", { class: "row end" }, h("button", { class: "btn", type: "button", onclick: closeModal }, "Cancel"), save));
  f.pincode.addEventListener("input", () => {
    const hint = PIN_HINT[f.pincode.value.slice(0, 3)];
    if (hint && f.pincode.value.length === 6) { if (!f.city.value) f.city.value = hint[0]; if (!f.state.value) f.state.value = hint[1]; }
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    save.disabled = true; err.textContent = "";
    const body = { label, default: def.checked };
    for (const k of ["name", "phone", "pincode", "line1", "line2", "landmark", "city"]) body[k] = f[k].value;
    body.state = f.state.value;
    try {
      await call(a.id ? `/api/addresses/${a.id}` : "/api/addresses", { method: a.id ? "PUT" : "POST", body });
      closeModal();
      toast(a.id ? "Address updated" : "Address added", "ok", 2200);
      await reloadProfile();
      try { S.store = await call("/api/storefront"); } catch (_) {}
      if (done) done();
    } catch (ex) { err.textContent = ex.message; save.disabled = false; }
  });
  modal(h("div", {}, h("div", { class: "drawer-head" }, h("h3", {}, a.id ? "Edit your address" : "Add a new address"), h("button", { class: "icon-btn", onclick: closeModal, "aria-label": "Close" }, "✕")),
    h("div", { class: "ts-body" }, form)));
  setTimeout(() => (a.id ? f.line1 : f.phone).focus(), 50);
}

async function openAddressPicker() {
  let list = [];
  try { list = (await call("/api/addresses")).addresses; } catch (e) { toast(e.message, "bad"); return; }
  modal(h("div", {},
    h("div", { class: "drawer-head" }, h("h3", {}, "Choose your location"), h("button", { class: "icon-btn", onclick: closeModal, "aria-label": "Close" }, "✕")),
    h("div", { class: "ts-body" },
      h("div", { class: "small muted" }, "Delivery dates and stock are shown for your selected address."),
      list.map((a) => h("button", { class: "addr-opt" + (a.default ? " on" : ""), onclick: async () => { closeModal(); if (!a.default) await makeDefault(a.id); } },
        h("span", { class: "radio" + (a.default ? " on" : "") }), h("span", { class: "grow", style: "text-align:left" }, h("b", {}, `${a.name} · ${a.label}`),
          h("div", { class: "small muted" }, `${a.line1}, ${a.city} ${a.pincode}`)),
        h("span", { class: "btn link small", onclick: (e) => { e.stopPropagation(); closeModal(); openAddressForm(a, () => { S.lastRoute = null; route(); }); } }, "Edit"))),
      h("div", { class: "row between" }, h("button", { class: "btn", onclick: () => { closeModal(); openAddressForm(null, () => { S.lastRoute = null; route(); }); } }, "+ Add an address"),
        h("a", { class: "btn link small", href: "#/addresses", onclick: closeModal }, "Manage addresses ›")))));
}

function showWishlist() {
  $("main").replaceChildren(h("div", { class: "page" },
    h("div", { class: "crumbs small" }, h("a", { href: "#/account" }, "Your account"), " › ", h("b", {}, "Wishlist")),
    h("h1", { class: "page-title" }, "Your wishlist"),
    S.wish.length ? h("div", { class: "grid" }, S.wish.map((p) => productCard(p))) :
      h("div", { class: "empty" }, h("div", { class: "big" }, "♡"), h("p", {}, "Tap ♡ on any product to save it here."))));
}

// ================================================================== Trusted Surface: checkout approval
async function openApprovalById(id) {
  try {
    const block = await call(`/api/approvals/${id}`);
    if (block.checkout && block.checkout.status && block.checkout.status !== "awaiting_approval") {
      toast(`This checkout is ${block.checkout.status.replace(/_/g, " ")}.`, "info", 3500);
      return;
    }
    openApproval(block);
  } catch (e) { toast(e.message, "bad"); }
}

function openApproval(b) {
  const c = b.checkout;
  if (b.demo_sms) toast("📱 SMS (demo): " + b.demo_sms, "sms", 15000);
  const needsOtp = (c.policy.requirements || []).includes("otp");
  const otp = h("input", { class: "otp", maxlength: "6", inputmode: "numeric", placeholder: "••••••", autocomplete: "one-time-code", "aria-label": "One-time passcode" });
  const err = h("div", { class: "err" });
  const cod = c.payment_method.type === "cod";
  const approveBtn = h("button", { class: "btn buy lg" }, cod ? `Place order · pay ${inr(c.total)} on delivery` : `Approve & pay ${inr(c.total)}`);
  const addrs = b.addresses || [];
  const cur = addrs.find((a) => a.id === c.shipping.address_id) || {};
  const addrList = h("div", { class: "addr-pick", hidden: true }, addrs.map((a) => h("label", { class: "addr-opt" + (a.id === c.shipping.address_id ? " on" : "") },
      h("input", { type: "radio", name: "ts-addr", checked: a.id === c.shipping.address_id, onchange: () => switchAddress(c.checkout_id, a.id) }),
      h("span", { class: "grow" }, h("b", {}, `${a.name} · ${a.label}`), h("div", { class: "small muted" }, `${a.line1}, ${a.city} ${a.pincode}`),
        a.used_before ? null : h("div", { class: "tiny warn-text" }, "🔐 First delivery here: a one-time passcode will be needed")))),
    h("button", { class: "btn link small", type: "button", onclick: () => { closeModal(); openAddressForm(null, () => openApprovalById(c.checkout_id)); } }, "+ Add a new address"));
  const addrRow = h("div", { class: "ts-row" }, h("span", { class: "ico" }, "📍"),
    h("div", { class: "grow" }, h("b", {}, `Deliver to ${cur.name || ""} · ${c.shipping.label}`),
      h("div", { class: "small muted" }, `${cur.line1 ? cur.line1 + ", " : ""}${c.shipping.city} ${c.shipping.pincode} · arrives ${fmtDate(c.shipping.eta)}`), addrList),
    addrs.length ? h("button", { class: "btn sm", type: "button", onclick: () => { addrList.hidden = !addrList.hidden; } }, "Change") : null);

  // ---- payment: cards / UPI / Pay on Delivery (only when every item and the total allow it)
  const opts = b.payment_options || (S.profile.payment_methods || []).map((m) => ({ ...m, available: true }));
  const payRow = h("div", { class: "ts-sec" }, h("div", { class: "ts-sec-h" }, ico("card", 16), h("b", {}, "Payment method"), h("span", { class: "tiny muted" }, "Tokenised. The agent never sees card numbers.")),
    h("div", { class: "pay-opts" }, opts.map((m) => h("label", { class: "pay-opt" + (m.id === c.payment_method.id ? " on" : "") + (m.available ? "" : " off"), title: m.note || "" },
      h("input", { type: "radio", name: "ts-pay", checked: m.id === c.payment_method.id, disabled: !m.available, onchange: () => switchPayment(c.checkout_id, m.id) }),
      h("span", { class: "pay-ic" }, ico(m.type === "cod" ? "cash" : m.type === "upi" ? "phone" : "card", 18)),
      h("span", { class: "grow" }, h("b", {}, m.type === "cod" ? "Pay on Delivery" : m.label),
        h("small", {}, m.type === "cod" ? (m.available ? "Cash or UPI when it arrives" : m.note) : m.type === "upi" ? "UPI" : "Card"))))));

  // ---- vouchers: the agent applied the best one; change or remove it here
  const vouchers = b.vouchers || [];
  const applied = vouchers.find((v) => v.applied && v.eligible);
  const vBody = h("div", {});
  const vRow = h("div", { class: "ts-sec" }, h("div", { class: "ts-sec-h" }, ico("tag", 16),
      h("b", {}, applied ? `${applied.code} applied · you save ${inr(c.totals.coupon || applied.saving)}` : "Vouchers"),
      h("span", { class: "grow" }), h("button", { class: "btn sm", type: "button", onclick: () => { vBody.hidden = !vBody.hidden; } }, applied ? "Change" : `${vouchers.filter((v) => v.eligible).length} available`)),
    applied ? h("div", { class: "tiny muted" }, applied.label + (vouchers.filter((v) => v.eligible).length > 1 ? " · best of " + vouchers.filter((v) => v.eligible).length + " vouchers that apply" : "")) : null,
    vBody);
  vBody.hidden = true;
  vBody.append(voucherPicker(vouchers, applied && applied.code, async (code) => {
    try {
      const res = await call(`/api/approvals/${c.checkout_id}/voucher`, { method: "POST", body: { code, session_id: S.chatId } });
      if (res.block) { openApproval(res.block); toast(code ? `✓ ${code} applied. The merchant re-signed your order.` : "Voucher removed", "ok", 2600); }
    } catch (e) { toast(e.message, "bad"); }
  }), h("div", { class: "tiny muted" }, "Changing the voucher resets a negotiated price, so pick the voucher first, then negotiate."));

  // ---- negotiate: the shopper's agent haggles with the merchant's agent, live, inside the order page
  const neg = b.negotiation || { log: [], done: false, saved: 0 };
  const negBox = h("div", { class: "nego live" });
  const negBtn = h("button", { class: "btn sm ai", type: "button", disabled: !!neg.done }, ico("handshake", 15), neg.done ? (neg.saved ? `Saved ${inr(neg.saved)}` : "Best price reached") : "Negotiate");
  const negRow = h("div", { class: "ts-sec nego-sec" + (neg.done ? " done" : "") },
    h("div", { class: "ts-sec-h" }, ico("handshake", 16), h("div", { class: "grow" }, h("b", {}, neg.done ? (neg.saved ? `Negotiated: −${inr(neg.saved)}` : "Negotiated") : "Ask for a better price"),
      h("div", { class: "tiny muted" }, neg.done ? "The seller's agent agreed this price and re-signed the order." : "Your agent haggles with the seller's agent (3 rounds max). It can't go below the seller's margin floor.")), negBtn),
    neg.log && neg.log.length ? negotiationLines(neg.log) : negBox);
  negBtn.addEventListener("click", async () => {
    negBtn.disabled = true;
    negBtn.replaceChildren(h("span", { class: "spinner" }), "Negotiating…");
    negBox.replaceChildren(h("div", { class: "line you typing" }, h("span", { class: "who" }, "🛒"), h("div", { class: "b" }, "Your agent is making an offer…")));
    try {
      const res = await call(`/api/approvals/${c.checkout_id}/negotiate`, { method: "POST", body: { session_id: S.chatId } });
      const log = (res.negotiation && res.negotiation.log) || [];
      negBox.replaceChildren();
      for (const r of log) {
        negBox.append(h("div", { class: "line you pop" }, h("span", { class: "who", title: "Your agent" }, "🛒"), h("div", { class: "b" }, r.shopper_agent)));
        await sleep(650);
        negBox.append(h("div", { class: "line merchant pop" }, h("span", { class: "who", title: "Seller's agent" }, "🏪"), h("div", { class: "b" }, String(r.merchant_agent).replace(/^Merchant agent:\s*/, ""))));
        await sleep(750);
      }
      const saved = res.negotiation ? res.negotiation.saved : 0;
      negBox.append(h("div", { class: "nego-result" }, saved ? `🎉 Saved ${inr(saved)} · new total ${inr(res.negotiation.after_total)}` : "The seller is already at its best price."));
      await sleep(900);
      if (res.block) openApproval(res.block);
    } catch (e) { toast(e.message, "bad"); negBtn.disabled = false; negBtn.replaceChildren(ico("handshake", 15), "Negotiate"); }
  });

  const lines = c.items.map((li) => ({ ...li, emoji: ((S.cart && S.cart.items.find((x) => x.sku === li.sku)) || {}).emoji || "🛍️" }));
  modal(h("div", { class: "ts" },
    h("div", { class: "ts-head" }, h("span", { class: "shield" }, "🛡️"),
      h("div", { class: "grow" }, h("div", { class: "t" }, "Review your order"),
        h("div", { class: "s" }, "Trusted Surface: this screen is plain code. The AI can't press these buttons or sign for you."))),
    h("div", { class: "ts-body" },
      holdBadge(c.hold),
      h("div", { class: "ts-items" }, lines.map((li) => h("div", { class: "it" }, thumb(li.sku, li.emoji),
        h("div", { class: "grow" }, h("div", {}, li.name), h("div", { class: "small muted" }, `Qty ${li.qty} × ${inr(li.unit_price)}`)), h("b", {}, inr(li.line_total))))),
      addrRow, payRow, vRow, negRow,
      priceBox({ subtotal: c.totals.subtotal, coupon: c.totals.coupon, couponCode: c.coupon_code || (applied && applied.code) || "", negotiated: c.totals.negotiated, shipping: c.totals.shipping, total: c.total, items: c.items.reduce((a, i) => a + i.qty, 0), tax: c.tax }),
      cod ? h("div", { class: "cod-note" }, ico("cash", 16), `Keep ${inr(c.total)} ready in cash, or pay by UPI to the delivery partner.`) : null,
      h("details", { class: "box" }, h("summary", {}, `Guardian checks · ${c.policy.decision.replace(/_/g, " ").toLowerCase()}`), policyList(c.policy.trace)),
      h("details", { class: "box" }, h("summary", {}, "Cryptographic proof"),
        h("div", { class: "small mono", style: "margin-top:6px;word-break:break-all" },
          `Merchant-signed checkout ${c.checkout_id} · EdDSA (Ed25519) signature …${c.merchant_signature} · expires in ${c.expires_in_min} min. ` +
          "Approving signs a checkout mandate and a payment mandate bound to this exact cart (AP2-style).")),
      needsOtp ? h("div", { class: "otp-row" }, h("b", { class: "small" }, "🔐 Enter the one-time passcode we sent you"),
        h("span", { class: "tiny muted" }, "Required because: " + ((c.policy.trace || []).filter((t) => t.outcome === "REQUIRE_STEP_UP").map((t) => t.message).join(" ") ||
          `this order is above your ${inr((S.profile.guardrails || {}).step_up_threshold)} passcode threshold.`)), otp) : null,
      err),
    h("div", { class: "ts-foot" }, h("button", { class: "btn", onclick: () => rejectApproval(c.checkout_id) }, "Don't buy"), approveBtn)));
  approveBtn.addEventListener("click", async () => {
    approveBtn.disabled = true;
    err.replaceChildren();
    try {
      const res = await call(`/api/approvals/${c.checkout_id}/approve`, { method: "POST", body: { otp: otp.value, session_id: S.chatId } });
      if (!res.ok) {
        err.append(h("div", {}, res.message));
        if (res.code === "stale_checkout") {
          err.append(h("button", {class:"btn sm", onclick:() => {closeModal(); openCart(); refreshCart();}}, "Review current cart"));
          return;
        }
        if (res.alternatives && res.alternatives.length) err.append(h("div", { class: "row wrap", style: "margin-top:6px" }, res.alternatives.map((a) =>
          h("button", { class: "btn sm", onclick: () => switchPayment(c.checkout_id, a.id) }, "Pay with " + a.label))));
        approveBtn.disabled = false;
        return;
      }
      showOrderPlaced(res);
    } catch (e) { err.textContent = e.message; approveBtn.disabled = false; }
  });
  if (needsOtp) setTimeout(() => otp.focus(), 60);
}

function negotiationLines(log) {
  return h("div", { class: "nego" }, log.map((r) => [
    h("div", { class: "line you" }, h("span", { class: "who", title: "Your agent" }, "🛒"), h("div", { class: "b" }, r.shopper_agent)),
    h("div", { class: "line merchant" }, h("span", { class: "who", title: "Seller's agent" }, "🏪"), h("div", { class: "b" }, String(r.merchant_agent).replace(/^Merchant agent:\s*/, "")))]));
}

function receiptDetails(res) {
  const receipt = {demo:true, order:res.order.order_id, total:res.order.total, currency:"INR",
    ...res.receipt, effort_estimate:res.effort?.reduction || null};
  const url = "data:application/json;charset=utf-8," + encodeURIComponent(JSON.stringify(receipt,null,2));
  return h("details",{class:"receipt-details"},
    h("summary",{}, "View demo receipt"),
    h("pre",{},JSON.stringify(receipt,null,2)),
    h("a",{href:url, download:receipt.order + "-receipt.json"}, "Save JSON"));
}

function showOrderPlaced(res) {
  const o = res.order || {};
  const e = res.effort;
  modal(h("div", { class: "success" },
    h("div", { class: "tick" }, "✓"),
    h("h2", { style: "margin:4px 0 0" }, "Order placed"),
    md(res.message),
    e && e.reduction ? h("div", { class: "badge ok", style: "font-size:13px;padding:6px 12px" },
      `Estimated · ${e.reduction.time_pct}% less time and ${e.reduction.actions_pct}% fewer clicks than shopping manually`) : null,
    res.receipt ? receiptDetails(res) : null,
    res.receipt ? h("div", { class: "tiny muted mono", style:"overflow-wrap:anywhere" }, `Payment ${res.receipt.payment_id} · mandates ${(res.receipt.mandates || []).join(", ")}`) : null,
    h("div", { class: "row", style: "margin-top:8px" }, h("button", { class: "btn", onclick: () => { closeModal(); nav("#/orders"); } }, "View your orders"),
      h("button", { class: "btn buy", onclick: closeModal }, "Continue shopping"))));
  const chat = currentChat();
  if (chat && thread) {
    const turn = { role: "assistant", text: res.message, blocks: o.order_id ? [{ type: "order", order: o }] : [], mode: "deterministic", usage: null, trace: [], secs: 0 };
    chat.turns.push(turn);
    chat.updated = Date.now();
    saveChats();
    if ((location.hash || "").startsWith("#/chat")) { thread.append(botMsg(turn, false)); scrollChat(); }
  }
  refreshCart();
  refreshMetrics();
  refreshNotifications();
}

async function switchAddress(checkoutId, addressId) {
  try {
    const res = await call(`/api/approvals/${checkoutId}/switch-address`, { method: "POST", body: { address_id: addressId, session_id: S.chatId } });
    if (res.block) { openApproval(res.block); toast("Delivery address changed. The merchant re-signed the order for the new address.", "ok", 3500); }
  } catch (e) { toast(e.message, "bad"); }
}

async function switchPayment(checkoutId, pmId) {
  try {
    const res = await call(`/api/approvals/${checkoutId}/switch-payment`, { method: "POST", body: { payment_method_id: pmId, session_id: S.chatId } });
    if (res.block) openApproval(res.block); else toast(res.message || "Could not switch payment method", "bad");
  } catch (e) { toast(e.message, "bad"); }
}

async function rejectApproval(id) {
  try { await call(`/api/approvals/${id}/reject`, { method: "POST", body: { session_id: S.chatId } }); } catch (_) {}
  closeModal();
  toast("Order not placed. Nothing was charged.", "info", 3000);
}

// ================================================================== Trusted Surface: subscription authorisation
function openSubscriptionApproval(b) {
  const s = b.subscription;
  const btn = h("button", { class: "btn primary lg" }, "Sign & authorise");
  modal(h("div", {},
    h("div", { class: "ts-head" }, h("span", { class: "shield" }, "🔁"), h("div", { class: "grow" }, h("div", { class: "t" }, "Authorise a standing order"),
      h("div", { class: "s" }, "You sign an open mandate once. The agent can then reorder only within these limits."))),
    h("div", { class: "ts-body" },
      h("dl", { class: "kv" }, h("dt", {}, "Item"), h("dd", {}, `${s.name} ×${s.qty}`), h("dt", {}, "Schedule"), h("dd", {}, `Every ${s.interval_days} days, first on ${fmtDate(s.next_date)}`),
        h("dt", {}, "Price cap"), h("dd", {}, `${inr(s.max_amount)} per delivery`), h("dt", {}, "Limit"), h("dd", {}, `At most ${s.max_occurrences} deliveries`)),
      h("div", { class: "small muted" }, "Signed with Ed25519. You can pause, skip or cancel at any time.")),
    h("div", { class: "ts-foot" }, h("button", { class: "btn", onclick: closeModal }, "Not now"), btn)));
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const res = await call(`/api/subscriptions/${s.id}/authorize`, { method: "POST", body: { session_id: S.chatId } });
      closeModal();
      toast("✓ " + String(res.message || "Authorised").replace(/\*\*/g, ""), "ok", 5000);
      if ((location.hash || "").startsWith("#/subscriptions")) { S.lastRoute = null; route(); }
    } catch (e) { toast(e.message, "bad"); btn.disabled = false; }
  });
}

// ================================================================== background agent actions (skip / pause / subscribe from pages)
async function agentAction(message) {
  if (S.busy) { toast("The agents are busy, please try again in a moment.", "info", 2500); return; }
  S.busy = true;
  toast("✨ Asking the agent…", "info", 1500);
  try {
    const chat = currentChat() || S.chats.find((c) => c.id === newChatRecord(message));
    const res = await call("/api/chat", { method: "POST", body: { message, session_id: chat.id, disabled_connectors: [...S.disabled] } });
    chat.turns.push({ role: "user", text: message });
    chat.turns.push({ role: "assistant", text: res.text, blocks: res.blocks, mode: res.mode, usage: res.usage, fallbacks: res.fallbacks || [],
      trace: compactTrace(res.trace), secs: 0, suggestions: res.suggestions || [] });
    chat.updated = Date.now();
    saveChats();
    renderChatList();
    toast(String(res.text).replace(/\*\*/g, "").slice(0, 220), "ok", 6000);
    const appr = (res.blocks || []).find((b) => b.type === "approval");
    if (appr) appr.kind === "subscription" ? openSubscriptionApproval(appr) : openApproval(appr);
    if (res.cart) setCart(res.cart);
    S.store = await call("/api/storefront");
    S.lastRoute = null;
    route();
  } catch (e) { toast(e.message, "bad"); } finally { S.busy = false; refreshMetrics(); }
}

// ================================================================== live sync (every second)
// The server returns a fingerprint per area (cart, orders, refills, notifications, profile, agents). Only areas whose
// fingerprint changed are re-drawn, so whatever the agent does in chat - or another tab, or the operations console -
// shows up on this page within a second, without a reload and without losing your scroll position or open tab.
const SYNC = { parts: null, timer: null, busy: false, fails: 0 };
function startSync() {
  if (SYNC.timer) return;
  SYNC.timer = setInterval(syncNow, 1000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) syncNow(); });
}
function stopSync() { clearInterval(SYNC.timer); SYNC.timer = null; SYNC.parts = null; }
const typing = () => { const a = document.activeElement; return a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && $("main").contains(a); };
async function syncNow() {
  if (SYNC.busy || document.hidden || !S.profile) return;
  SYNC.busy = true;
  try {
    const st = await api("/api/sync");
    SYNC.fails = 0;
    document.body.classList.remove("sync-lost");
    const prev = SYNC.parts;
    SYNC.parts = st.parts;
    if (!prev) return;
    const changed = (k) => prev[k] !== st.parts[k];
    const page = (location.hash || "#/home").slice(2).split(/[/?]/)[0];
    if (changed("cart")) { await refreshCart(); bump($("cart-count")); }
    if (changed("notes")) { await refreshNotifications(); if (!$("bell-count").hidden) bump($("bell-count")); }
    if (changed("orders") || changed("subs")) refreshMetrics();
    if (changed("orders") && page === "orders") await showOrders({ soft: true });
    if ((changed("subs") || changed("orders")) && page === "subscriptions") await showSubscriptions({ soft: true });
    if (changed("profile")) {
      await reloadProfile();
      if (["addresses", "controls", "account"].includes(page) && $("modal").hidden && !typing()) { S.lastRoute = null; route(); }
    }
    if (changed("agents") && window.Pilot && Pilot.loadAgents) Pilot.loadAgents();
    if (changed("catalog")) {   // the seller restocked or re-priced: refresh what is on screen
      if (["search", "home", "offers", "compare"].includes(page) && $("modal").hidden && !typing() && !S.busy) { S.lastRoute = null; route(); }
      const d = $("product-drawer");
      if (d && !d.hidden && d.dataset.sku && !S.busy) openProduct(d.dataset.sku);
      toast("Stock and prices just updated", "info", 2000);
    }
  } catch (e) {
    if (e.status === 401) { stopSync(); signOut(); return; }
    if (++SYNC.fails >= 3) document.body.classList.add("sync-lost");
  } finally { SYNC.busy = false; }
}
function bump(el) { if (!el) return; el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump"); }

// ================================================================== metrics, notifications
async function refreshMetrics() {
  try {
    const m = await call("/api/metrics");
    S.metrics = m;
    $("usage").replaceChildren(...[
      h("div", { class: "usage-row" }, ico("clock", 16), h("span", {}, h("b", {}, `${m.effort_minutes_saved} min`), " saved with the agent")),
      h("div", { class: "usage-row" }, ico("trend", 16), m.avg_effort_reduction_pct
        ? h("span", {}, h("b", {}, `−${m.avg_effort_reduction_pct}%`), " shopping effort vs. doing it yourself")
        : h("span", {}, "Effort saved appears after your first agent purchase"))]);
  } catch (_) {}
}

async function refreshNotifications() {
  try {
    const { notifications } = await call("/api/notifications");
    const unread = notifications.filter((n) => !n.read).length;
    $("bell-count").hidden = !unread;
    $("bell-count").textContent = unread;
    $("notif-panel").replaceChildren(h("div", { class: "row between", style: "padding:4px 8px 8px" }, h("b", {}, "Notifications"), h("span", { class: "small muted" }, `${unread} unread`)),
      ...(notifications.length ? notifications.map((n) => h("div", { class: "notif" + (n.read ? "" : " unread") },
        h("b", {}, n.title), h("div", { class: "small" }, n.body), h("div", { class: "tiny muted" }, new Date(n.ts).toLocaleString("en-IN")),
        n.action && n.action.type === "approve_checkout" ? h("div", {}, h("button", { class: "btn sm buy", onclick: () => { $("notif-panel").hidden = true; openApprovalById(n.action.checkout_id); } }, "Review & approve")) : null))
        : [h("div", { class: "empty small" }, "No notifications yet. Auto-refills and delivery updates show up here.")]));
  } catch (_) {}
}

// ================================================================== overlays
function openDrawer(d) {
  closeOverlays();
  $("scrim").hidden = false;
  d.hidden = false;
  document.body.classList.add("drawer-open");
}
function menusUp() { document.body.classList.toggle("menus-up", !$("account-menu").hidden || !$("notif-panel").hidden); }
function closeBtn() { return h("button", { class: "icon-btn", onclick: closeOverlays, "aria-label": "Close" }, ico("close", 20)); }
function closeOverlays() {
  for (const id of ["cart-drawer", "product-drawer", "notif-panel", "account-menu"]) $(id).hidden = true;
  if (typeof suggestSoon === "function") suggestSoon();
  document.body.classList.remove("menus-up");
  $("scrim").hidden = true;
  document.body.classList.remove("drawer-open");
}
function modal(content, wide) {
  const card = $("modal-card");
  card.className = "modal-card" + (wide ? " wide" : "");
  card.replaceChildren(content);
  $("modal").hidden = false;
}
function closeModal() { $("modal").hidden = true; }

// ================================================================== wiring
document.addEventListener("DOMContentLoaded", async () => {
  $("menu-btn").addEventListener("click", () => {
    const shell = $("shell");
    if (window.innerWidth <= 960) shell.classList.toggle("side-open"); else shell.classList.toggle("side-collapsed");
  });
  $("new-chat").addEventListener("click", () => { S.chatId = null; S.lastRoute = null; nav("#/chat"); });
  if (window.hydrateIcons) hydrateIcons(document);
  $("search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("search-input").value.trim();
    const sub = $("search-cat").value;
    nav(`#/search?q=${encodeURIComponent(q)}${sub ? "&sub=" + sub : ""}`);
  });
  $("search-ask").addEventListener("click", () => {
    const q = $("search-input").value.trim();
    if (!q) { $("search-input").focus(); toast("Type what you're looking for, then ask the AI.", "info", 2500); return; }
    ask(q);
  });
  $("cart-btn").addEventListener("click", openCart);
  $("scrim").addEventListener("click", closeOverlays);
  $("bell").addEventListener("click", (e) => { e.stopPropagation(); const p = $("notif-panel"); const was = p.hidden; closeOverlays(); p.hidden = !was; menusUp(); refreshNotifications(); });
  $("account-btn").addEventListener("click", (e) => { e.stopPropagation(); const m = $("account-menu"); const was = m.hidden; closeOverlays(); m.hidden = !was; menusUp(); });
  // Clicking the header (account, orders, cart, alerts, a department) means "I'm browsing now": the assistant tucks
  // itself into the orb so nothing opens behind it. If the agent is still working it stays, and menus float above it.
  document.querySelector(".topnav").addEventListener("click", (e) => {
    if (e.isTrusted && e.target.closest("#account-btn, #bell, #cart-btn, .nav-orders, #deliver, .logo")) Pilot.yieldTo();
  }, true);
  $("catbar").addEventListener("click", (e) => {
    const a = e.isTrusted && e.target.closest("a");
    if (!a) return;
    const dept = a.closest(".dept");
    if (dept && a.closest(".mega")) { dept.classList.add("shut"); a.blur(); }   // close the department menu once you pick
    Pilot.yieldTo();
  });
  $("deliver").addEventListener("click", () => openAddressPicker());
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#account-menu") && !e.target.closest("#account-btn")) $("account-menu").hidden = true;
    if (!e.target.closest("#notif-panel") && !e.target.closest("#bell")) $("notif-panel").hidden = true;
    if (!e.target.closest(".composer .menu")) closeComposerMenus();
    menusUp();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeOverlays(); closeModal(); } });
  $("modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
  window.addEventListener("hashchange", route);
  window.addEventListener("popstate", route);
  setInterval(() => { if (CP.token && S.profile) { refreshNotifications(); refreshMetrics(); } }, 20000);
  if (CP.token) {
    try { await enter(await api("/api/me")); return; } catch (_) { CP.setToken(""); }
  }
  showSignin();
});
