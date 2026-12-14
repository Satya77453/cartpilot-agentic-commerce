/* CartPilot operations console: overview, shoppers & guardrails, agent studio, policy studio + simulator,
   human review queue, catalog, tamper-evident audit log and simulation controls. */
"use strict";

const $ = (id) => document.getElementById(id);
let adminToken = sessionStorage.getItem("cp_admin_token") || "";
const A = { overview: null, users: null, agents: null, policies: null, me: null, keep: {} };   // keep: filters that survive live refreshes

async function adminApi(path, opts = {}) {
  const saved = CP.token;
  CP.token = adminToken;
  try { return await api(path, opts); } finally { CP.token = saved; }
}
const avClass = (id) => "av-" + (Math.abs([...String(id)].reduce((a, c) => a + c.charCodeAt(0), 0)) % 4);
const cap = (s) => String(s || "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "–");
const ACTION_LABEL = { DENY: "Block", ESCALATE: "Send to human review", REQUIRE_STEP_UP: "Ask for a passcode", REQUIRE_APPROVAL: "Ask the shopper to approve" };
const ACTION_BADGE = { DENY: "bad", ESCALATE: "warn", REQUIRE_STEP_UP: "info", REQUIRE_APPROVAL: "brand" };
const RULE_ICON = { order_value_above: "card", item_price_above: "tag", category_block: "grid", brand_block: "shield", max_quantity: "box", quiet_hours: "clock", new_account: "user" };
const SKILL_ICON = { search: "search", cart: "cart", checkout: "card", post_purchase: "truck" };
const COLORS = ["#5b3df5", "#0ea5e9", "#16a34a", "#db2777", "#f59e0b", "#e8431f", "#0f766e", "#14142b"];
const EMOJIS = ["🤖", "🎧", "📱", "🥗", "👗", "🛟", "🏠", "🎁", "💪", "🐾", "🧸", "💄", "⚡", "🧭", "🛒", "📦"];

const PAGES = [
  { sec: "Monitor" },
  { id: "overview", icon: "grid", label: "Overview", sub: "Business, agent and safety health at a glance" },
  { id: "reviews", icon: "users", label: "Human review", sub: "Refunds, identity checks and policy escalations waiting for a person" },
  { sec: "Build" },
  { id: "agents", icon: "bot", label: "Agent studio", sub: "Create specialist agents: skills, scope, limits and instructions" },
  { id: "policies", icon: "policy", label: "Policy studio", sub: "Global guardrails, custom rules and a simulator to test them" },
  { id: "users", icon: "user", label: "Shoppers & guardrails", sub: "Create shopper profiles and set each one's spending guardrails" },
  { sec: "Operate" },
  { id: "inventory", icon: "box", label: "Inventory", sub: "Stock by warehouse, restock, prices and an AI restock plan. Shoppers see changes within a second" },
  { id: "protocols", icon: "globe", label: "Agent protocols", sub: "ACP checkout for outside AI agents: run it end to end and inspect every request, token and webhook" },
  { id: "ml", icon: "spark", label: "ML model lab", sub: "Six recommenders and a learned ranker: offline metrics, learned weights, rules, retrain and a playground" },
  { id: "catalog", icon: "grid", label: "Catalog", sub: "Real products by department and where they came from" },
  { id: "audit", icon: "audit", label: "Audit log", sub: "Hash-chained record of every decision the platform made" },
  { id: "sim", icon: "clock", label: "Simulation", sub: "Move time forward to see deliveries, alerts and autonomous refills" },
];

// ------------------------------------------------------------------------ shell
function renderNav() {
  const cur = (location.hash || "#overview").slice(1).split("?")[0];
  const o = A.overview;
  const open = o ? o.metrics.open_escalations : 0;
  $("adm-nav").replaceChildren(...PAGES.map((p) => p.sec ? h("div", { class: "sec" }, p.sec)
    : h("a", { href: "#" + p.id, class: p.id === cur ? "on" : "" }, ico(p.icon, 18), p.label,
      p.id === "reviews" && open ? h("span", { class: "cnt alert" }, open) : null,
      p.id === "agents" && o ? h("span", { class: "cnt" }, o.counts.agents) : null,
      p.id === "policies" && o ? h("span", { class: "cnt" }, o.counts.policies) : null,
      p.id === "users" && o ? h("span", { class: "cnt" }, o.counts.shoppers) : null)));
}

function setTitle(id) {
  const p = PAGES.find((x) => x.id === id) || PAGES[1];
  $("page-title").textContent = p.label;
  $("page-sub").textContent = p.sub;
  document.title = `${p.label} · CartPilot Console`;
}

const pageId = () => (location.hash || "#overview").slice(1).split("?")[0] || "overview";

async function route(opts = {}) {
  const id = pageId();
  const view = $("view");
  const y = window.scrollY;
  if (!opts.soft) {
    setTitle(id);
    renderNav();
    closeDrawer();
    view.replaceChildren(h("div", { class: "loading" }, h("span", { class: "spinner" }), "Loading…"));
  }
  try {
    const fn = { overview: pageOverview, reviews: pageReviews, agents: pageAgents, policies: pagePolicies, users: pageUsers,
      catalog: pageCatalog, inventory: pageInventory, ml: pageML, audit: pageAudit, sim: pageSim, protocols: pageProtocols }[id] || pageOverview;
    await fn(view);
  } catch (e) {
    if (!opts.soft) view.replaceChildren(h("div", { class: "err" }, "Could not load this page: " + e.message));
  }
  if (opts.soft) window.scrollTo(0, y);
  else view.focus({ preventScroll: true });
}

// ------------------------------------------------------------------------ live sync (every second)
// The server returns a fingerprint per area; a page is re-drawn only when an area it shows changed, and never while
// a drawer is open or you are typing - so orders, reviews, shoppers and agent activity appear here within a second.
const SYNC = { parts: null, busy: false, fails: 0 };
const PAGE_PARTS = { overview: ["orders", "users", "reviews", "agents", "metrics", "clock"], reviews: ["reviews"], agents: ["agents"],
  policies: ["policies"], users: ["users", "orders"], audit: ["audit"], sim: ["clock", "orders"], catalog: [], ml: [], protocols: [], inventory: ["inventory", "orders"] };
async function adminSync() {
  if (SYNC.busy || document.hidden || !adminToken) return;
  SYNC.busy = true;
  try {
    const st = await adminApi("/api/admin/sync");
    SYNC.fails = 0;
    $("sync").classList.remove("lost");
    $("sync").title = "Synced " + new Date().toLocaleTimeString("en-IN");
    const prev = SYNC.parts;
    SYNC.parts = st.parts;
    if (!prev) return;
    const changed = Object.keys(st.parts).filter((k) => prev[k] !== st.parts[k]);
    if (!changed.length) return;
    if (changed.some((k) => ["orders", "users", "reviews", "agents", "policies", "metrics", "clock"].includes(k))) await refreshHeader();
    const a = document.activeElement;
    const typing = a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && $("view").contains(a) && a.value;
    if ((PAGE_PARTS[pageId()] || []).some((k) => changed.includes(k)) && $("drawer").hidden && !typing) {
      await route({ soft: true });
      $("view").classList.remove("synced"); void $("view").offsetWidth; $("view").classList.add("synced");
    }
  } catch (e) {
    if (++SYNC.fails >= 3) $("sync").classList.add("lost");
  } finally { SYNC.busy = false; }
}

async function refreshHeader() {
  A.overview = await adminApi("/api/admin/overview");
  const m = A.overview.metrics;
  $("clock").replaceChildren(ico("clock", 13), " Store time " + new Date(m.clock).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }));
  $("model").textContent = m.llm_available ? "AI agents: online" : "AI agents: offline rules mode";
  renderNav();
}

function openDrawer(title, body, foot, wide) {
  const d = $("drawer");
  d.style.width = wide ? "min(1000px, 100vw)" : "";
  d.replaceChildren(...[h("div", { class: "dr-head" }, h("h3", { class: "grow" }, title),
    h("button", { class: "abtn sm", onclick: closeDrawer, "aria-label": "Close" }, ico("close", 16))),
    h("div", { class: "dr-body" }, body), foot ? h("div", { class: "dr-foot" }, foot) : null].filter(Boolean));
  d.hidden = false;
  $("scrim").hidden = false;
}
function closeDrawer() { $("drawer").hidden = true; $("scrim").hidden = true; }

const fld = (label, input, hint, cls) => h("label", { class: "fld " + (cls || "") }, label, input, hint ? h("small", {}, hint) : null);
const card = (title, sub, ...body) => h("section", { class: "card" }, h("div", { class: "card-head" }, h("div", { class: "grow" }, h("h2", {}, title), sub ? h("p", {}, sub) : null)), ...body);
const kpi = (icon, value, label, c = "") => h("div", { class: "kpi " + c }, h("div", { class: "k-ic" }, ico(icon, 18)), h("div", { class: "v" }, value), h("div", { class: "l" }, label));

// ------------------------------------------------------------------------ overview
async function pageOverview(view) {
  await refreshHeader();
  const o = A.overview, m = o.metrics, c = o.counts;
  const max = Math.max(1, ...o.gmv_by_day.map((d) => d.total));
  const usage = Object.entries(o.agent_usage || {}).sort((a, b) => b[1] - a[1]);
  const agents = (await adminApi("/api/admin/agents")).agents;
  const uMax = Math.max(1, ...usage.map((u) => u[1]));
  const dMax = Math.max(1, ...o.catalog.departments.map((d) => d.count));
  view.replaceChildren(
    h("div", { class: "kpis" },
      kpi("card", inr(c.gmv), "Gross merchandise value", "c1"), kpi("box", c.orders, "Orders"),
      kpi("bot", m.orders_agentic, "Orders placed via the agent", "c3"), kpi("refresh", m.auto_replenishments, "Autonomous refills"),
      kpi("users", c.shoppers, `Shoppers (${c.created_shoppers} created)`), kpi("clock", `${m.effort_minutes_saved} min`, "Shopper time saved", "c1"),
      kpi("shieldCheck", m.approvals, "Payments approved by shoppers", "c3"), kpi("users", m.open_escalations, "Waiting for human review", m.open_escalations ? "c2" : "")),
    h("div", { class: "grid3" },
      card("Sales, last 14 days", "Order value per day (store time)",
        h("div", { class: "bars" }, o.gmv_by_day.map((d) => h("div", { class: "b" },
          h("div", { class: "col", style: `height:${Math.max(2, Math.round(140 * d.total / max))}px`, "data-v": inr(d.total) }),
          h("span", { class: "d" }, new Date(d.day + "T00:00:00").toLocaleDateString("en-IN", { day: "2-digit", month: "short" })))))),
      card("Safety", "Guardrails that fired",
        h("div", { class: "safety" },
          h("div", {}, h("b", {}, m.injections_blocked), h("span", {}, "Prompt injections neutralised")),
          h("div", {}, h("b", {}, m.jailbreak_attempts), h("span", {}, "Jailbreak attempts")),
          h("div", {}, h("b", {}, m.tool_denials), h("span", {}, "Tool / scope denials")),
          h("div", {}, h("b", {}, m.verifier_rejections), h("span", {}, "Bad picks removed")),
          h("div", {}, h("b", {}, m.grounding_fallbacks), h("span", {}, "Ungrounded answers replaced")),
          h("div", {}, h("b", {}, m.step_ups), h("span", {}, "Passcodes required"))))),
    h("div", { class: "grid2" },
      card("Recent orders", null, h("div", { class: "tbl" }, h("table", { class: "t" },
        h("tr", {}, ["Order", "Shopper", "Items", "Total", "Status"].map((x) => h("th", {}, x))),
        o.recent_orders.map((r) => h("tr", {}, h("td", { class: "mono small" }, r.id), h("td", {}, r.customer), h("td", {}, r.items),
          h("td", {}, inr(r.total)), h("td", {}, h("span", { class: "badge " + (r.status === "delivered" ? "ok" : r.status === "delayed" ? "warn" : ["cancelled", "refunded", "returned"].includes(r.status) ? "bad" : "info") }, cap(r.status)))))))),
      card("Agent usage", "Conversations per specialist agent",
        usage.length ? usage.map(([id, n]) => { const a = agents.find((x) => x.id === id) || { name: id, icon: "🤖" };
          return h("div", { class: "hbar" }, h("span", {}, `${a.icon} ${a.name}`), h("span", { class: "track" }, h("i", { style: `width:${100 * n / uMax}%` })), h("b", {}, n)); })
          : h("div", { class: "empty small" }, "No specialist agents used yet. Shoppers pick them in the assistant's agent menu."),
        h("div", { class: "section-t", style: "margin-top:16px" }, "Catalog by department"),
        o.catalog.departments.map((d) => h("div", { class: "hbar" }, h("span", {}, d.label), h("span", { class: "track" }, h("i", { style: `width:${100 * d.count / dMax}%` })), h("b", {}, d.count))))));
}

// ------------------------------------------------------------------------ human review
async function pageReviews(view) {
  const { escalations } = await adminApi("/api/admin/escalations");
  const open = escalations.filter((e) => e.status === "open");
  view.replaceChildren(
    h("div", { class: "kpis" }, kpi("users", open.length, "Open", open.length ? "c2" : ""), kpi("check", escalations.filter((e) => e.status === "approved").length, "Approved", "c1"),
      kpi("close", escalations.filter((e) => e.status === "rejected").length, "Rejected")),
    card("Review queue", "Refunds above the automatic limit, damaged high-value items, identity checks and orders your policies escalate.",
      escalations.length ? h("div", { class: "tbl" }, h("table", { class: "t" },
        h("tr", {}, ["ID", "Kind", "Shopper", "Amount", "Reason", "Status", ""].map((x) => h("th", {}, x))),
        escalations.map((e) => h("tr", {},
          h("td", { class: "mono small" }, e.id), h("td", {}, h("span", { class: "badge" }, cap(e.kind))), h("td", {}, e.customer_name), h("td", {}, inr(e.amount)),
          h("td", { class: "small" }, e.reason || "–", e.order_id ? h("div", { class: "tiny muted" }, e.order_id) : null),
          h("td", {}, h("span", { class: "badge " + (e.status === "open" ? "warn" : e.status === "approved" ? "ok" : "") }, cap(e.status))),
          h("td", {}, e.status === "open" ? h("div", { class: "row" },
            h("button", { class: "abtn sm primary", onclick: () => resolve(e.id, "approve") }, "Approve"),
            h("button", { class: "abtn sm", onclick: () => resolve(e.id, "reject") }, "Reject")) : h("span", { class: "tiny muted" }, e.resolved_by || "")))))) :
        h("div", { class: "empty" }, "Nothing to review. Try as Arjun: “return the Wavecrest headphones”, or create a policy that escalates big orders.")));
}

async function resolve(id, decision) {
  const note = decision === "reject" ? (prompt("Reason for rejection (shared with the shopper):") || "") : "Reviewed and approved";
  await adminApi(`/api/admin/escalations/${id}`, { method: "POST", body: { decision, note } });
  toast(`Escalation ${id} ${decision}d`, "ok", 2500);
  await refreshHeader();
  route();
}

// ------------------------------------------------------------------------ agent studio
async function pageAgents(view) {
  A.agents = await adminApi("/api/admin/agents");
  const { agents, departments, usage } = A.agents;
  const deptLabel = (id) => (departments.find((d) => d.id === id) || { label: id }).label;
  view.replaceChildren(
    card("How agents work", "Every agent runs on the same platform. What you set here is enforced in code, not just asked of the AI.",
      h("div", { class: "kpis" },
        kpi("sliders", "Skills", "Least privilege: an agent only gets the tools of the skills you tick"),
        kpi("grid", "Scope", "Departments it may search and buy from; everything else is blocked", "c3"),
        kpi("card", "Order cap", "Checkout above the cap is denied by the Guardian", "c2"),
        kpi("chat", "Instructions", "Tone and expertise for the AI; safety rules always win", "c1"))),
    h("div", { class: "agent-cards" },
      h("button", { class: "agent-card new", onclick: () => editAgent(null) }, ico("plus", 28), "Create a new agent", h("small", { class: "muted", style: "font-weight:400" }, "Start blank, or duplicate one below")),
      agents.map((a) => h("div", { class: "agent-card" },
        h("div", { class: "ag-top" }, h("span", { class: "ag-ico", style: `background:${a.color}` }, a.icon),
          h("div", { class: "grow" }, h("b", {}, a.name), h("small", {}, a.tagline || "")),
          a.builtin ? h("span", { class: "badge" }, "Built-in") : h("span", { class: "badge " + (a.status === "published" ? "ok" : "warn") }, a.status === "published" ? "Live" : "Draft")),
        h("div", { class: "ag-tags" }, a.skills.map((s) => h("span", { class: "badge brand" }, ico(SKILL_ICON[s], 12), cap(s === "post_purchase" ? "after-sales" : s))),
          (a.categories || []).length ? h("span", { class: "badge info" }, a.categories.map(deptLabel).join(", ")) : h("span", { class: "badge" }, "All departments"),
          a.max_order_value ? h("span", { class: "badge warn" }, "Up to " + inr(a.max_order_value)) : null),
        h("div", { class: "ag-instr" }, a.instructions || (a.builtin ? "The default agent: an orchestrator that hands off to the Search, Cart, Checkout and Post-purchase agents." : "No extra instructions.")),
        h("div", { class: "ag-foot" }, h("span", { class: "small muted grow" }, `${usage[a.id] || 0} conversations` + (Array.isArray(a.visibility) ? ` · ${a.visibility.length} shopper(s)` : " · all shoppers")),
          a.builtin ? null : h("button", { class: "abtn sm", onclick: () => editAgent(a) }, ico("edit", 14), "Edit"),
          h("button", { class: "abtn sm", title: "Duplicate", onclick: () => editAgent(Object.assign({}, a, { id: null, name: a.name + " copy", builtin: false, status: "draft" })) }, "Duplicate"))))));
}

async function editAgent(agent) {
  if (!A.agents) A.agents = await adminApi("/api/admin/agents");
  if (!A.users) A.users = await adminApi("/api/admin/users");
  const { skills, tools, departments } = A.agents;
  const a = Object.assign({ name: "", icon: "🤖", color: "#5b3df5", tagline: "", instructions: "", skills: ["search", "cart"], categories: [], max_order_value: "",
    starters: [], status: "published", visibility: "all" }, agent || {});
  const st = { icon: a.icon, color: a.color, skills: new Set(a.skills), cats: new Set(a.categories || []), vis: Array.isArray(a.visibility) ? "some" : "all",
    visIds: new Set(Array.isArray(a.visibility) ? a.visibility : []) };
  const name = h("input", { value: a.name, maxlength: "40", placeholder: "e.g. Monsoon Ready" });
  const tagline = h("input", { value: a.tagline || "", maxlength: "80", placeholder: "One line shoppers see in the agent menu" });
  const instr = h("textarea", { maxlength: "1500", placeholder: "How should this agent behave? e.g. Focus on rain gear. Ask about size before suggesting shoes. Mention the return window." }, a.instructions || "");
  const capIn = h("input", { type: "number", min: "0", step: "500", value: a.max_order_value || "", placeholder: "No cap" });
  const starters = h("textarea", { style: "min-height:70px", placeholder: "One per line (up to 4)" }, (a.starters || []).join("\n"));
  const status = h("select", {}, h("option", { value: "published", selected: a.status === "published" }, "Live: shoppers can pick it"), h("option", { value: "draft", selected: a.status === "draft" }, "Draft: hidden from shoppers"));
  const emojis = h("div", { class: "emojis" });
  const swatches = h("div", { class: "swatches" });
  const skillBox = h("div", { style: "display:grid;gap:8px" });
  const catBox = h("div", { class: "checks" });
  const visBox = h("div", {});
  const preview = h("div", { class: "preview" });
  const draw = () => {
    emojis.replaceChildren(...EMOJIS.map((e) => h("button", { type: "button", class: e === st.icon ? "on" : "", onclick: () => { st.icon = e; draw(); } }, e)));
    swatches.replaceChildren(...COLORS.map((c) => h("button", { type: "button", class: c === st.color ? "on" : "", style: `background:${c}`, "aria-label": c, onclick: () => { st.color = c; draw(); } })));
    skillBox.replaceChildren(...Object.entries(skills).map(([k, label]) => h("label", { class: "skill" + (st.skills.has(k) ? " on" : "") },
      (() => { const c = h("input", { type: "checkbox", checked: st.skills.has(k) }); c.addEventListener("change", () => { c.checked ? st.skills.add(k) : st.skills.delete(k); draw(); }); return c; })(),
      h("div", { class: "grow" }, h("b", {}, label), h("div", { class: "tools" }, (tools[k] || []).map((t) => h("span", { class: t.writes ? "w" : "", title: t.writes ? "Changes data" : "Read-only" }, t.name)))))));
    catBox.replaceChildren(h("label", { class: !st.cats.size ? "on" : "", onclick: (e) => { e.preventDefault(); st.cats.clear(); draw(); } }, "All departments"),
      ...departments.map((d) => h("label", { class: st.cats.has(d.id) ? "on" : "", onclick: (e) => { e.preventDefault(); st.cats.has(d.id) ? st.cats.delete(d.id) : st.cats.add(d.id); draw(); } }, `${d.label} (${d.count})`)));
    const shoppers = A.users.users.filter((u) => u.role === "shopper");
    visBox.replaceChildren(...[h("div", { class: "seg" },
      h("button", { type: "button", class: st.vis === "all" ? "on" : "", onclick: () => { st.vis = "all"; draw(); } }, "All shoppers"),
      h("button", { type: "button", class: st.vis === "some" ? "on" : "", onclick: () => { st.vis = "some"; draw(); } }, "Only selected shoppers")),
      st.vis === "some" ? h("div", { class: "checks", style: "margin-top:8px" }, shoppers.map((u) => h("label", { class: st.visIds.has(u.id) ? "on" : "", onclick: (e) => { e.preventDefault(); st.visIds.has(u.id) ? st.visIds.delete(u.id) : st.visIds.add(u.id); draw(); } }, u.name))) : null].filter(Boolean));
    const sk = [...st.skills];
    preview.replaceChildren(h("div", { class: "pv-title" }, "What shoppers see"),
      h("div", { class: "pv-card" },
        h("div", { class: "row" }, h("span", { class: "ag-ico", style: `background:${st.color};width:38px;height:38px;font-size:20px` }, st.icon),
          h("div", { class: "grow" }, h("b", {}, name.value || "New agent"), h("div", { class: "tiny muted" }, tagline.value || "Tagline"))),
        h("div", { class: "pv-hero" }, h("b", {}, "Good evening, Arjun"), h("span", { class: "tiny" }, tagline.value || "")),
        h("div", {}, starters.value.split("\n").filter((x) => x.trim()).slice(0, 4).map((x) => h("span", { class: "pv-chip" }, x))),
        h("div", { class: "ag-tags" }, sk.map((s) => h("span", { class: "badge brand" }, cap(s === "post_purchase" ? "after-sales" : s))),
          st.cats.size ? h("span", { class: "badge info" }, [...st.cats].map((c) => (departments.find((d) => d.id === c) || { label: c }).label).join(", ")) : null,
          capIn.value ? h("span", { class: "badge warn" }, "Up to " + inr(capIn.value)) : null)),
      h("p", { class: "tiny muted" }, "Enforced in code: tools outside the ticked skills are refused, products outside the departments are filtered out and can't be bought, and checkout above the cap is denied."));
  };
  [name, tagline, capIn, starters].forEach((el) => el.addEventListener("input", draw));
  draw();
  const err = h("div", { class: "err", hidden: true });
  const save = h("button", { class: "abtn primary", onclick: async () => {
    err.hidden = true;
    save.disabled = true;
    const body = { name: name.value, icon: st.icon, color: st.color, tagline: tagline.value, instructions: instr.value, skills: [...st.skills], categories: [...st.cats],
      max_order_value: capIn.value || null, starters: starters.value.split("\n").map((x) => x.trim()).filter(Boolean), status: status.value,
      visibility: st.vis === "all" ? "all" : [...st.visIds] };
    try {
      await adminApi(a.id ? `/api/admin/agents/${a.id}` : "/api/admin/agents", { method: a.id ? "PUT" : "POST", body });
      toast(`Agent “${body.name}” saved${body.status === "published" ? " and live in the shopper assistant" : " as a draft"}.`, "ok", 3500);
      closeDrawer(); await refreshHeader(); route();
    } catch (e) { err.textContent = e.message; err.hidden = false; } finally { save.disabled = false; }
  } }, ico("check", 16), a.id ? "Save changes" : "Create agent");
  const del = a.id ? h("button", { class: "abtn danger", onclick: async () => {
    if (!confirm(`Delete the agent “${a.name}”? Shoppers will no longer see it.`)) return;
    await adminApi(`/api/admin/agents/${a.id}`, { method: "DELETE" }); toast("Agent deleted", "ok", 2000); closeDrawer(); await refreshHeader(); route();
  } }, ico("trash", 16), "Delete") : null;
  openDrawer(a.id ? `Edit ${a.name}` : "Create an agent", h("div", { class: "dr-split" },
    h("div", { style: "display:flex;flex-direction:column;gap:14px" },
      h("div", { class: "fgrid" }, fld("Name", name), fld("Status", status), fld("Tagline", tagline, null, "span2")),
      fld("Icon", emojis), fld("Colour", swatches),
      h("div", { class: "section-t" }, "Skills (least privilege)"), skillBox,
      h("div", { class: "section-t" }, "Shopping scope"), catBox,
      fld("Maximum order value (₹)", capIn, "Checkout above this is denied for orders this agent prepares."),
      fld("Instructions for the AI", instr, "Personality and expertise. Platform rules (approvals, limits, privacy) always take priority."),
      fld("Conversation starters", starters),
      h("div", { class: "section-t" }, "Who can use it"), visBox, err),
    preview), h("div", { class: "row grow" }, del, h("span", { class: "grow" }), h("button", { class: "abtn", onclick: closeDrawer }, "Cancel"), save), true);
}

// ------------------------------------------------------------------------ policy studio
const SETTING_LABEL = {
  "spending.default_per_order_limit": "Default per-order limit (₹)", "spending.default_monthly_limit": "Default monthly limit (₹)",
  "spending.max_qty_per_sku": "Max quantity of one item",
  "consent.default_step_up_threshold": "Passcode above (₹, default)", "consent.step_up_on_new_address": "Passcode for a new delivery address",
  "returns.auto_refund_max": "Automatic refund limit (₹)", "negotiation.max_rounds": "Price negotiation rounds",
  "agents.max_steps": "Agent reasoning steps per turn", "agents.max_tool_calls_per_turn": "Agent tool calls per turn",
};

async function pagePolicies(view) {
  A.policies = await adminApi("/api/admin/policies");
  if (!A.users) A.users = await adminApi("/api/admin/users");
  if (!A.agents) A.agents = await adminApi("/api/admin/agents");
  const P = A.policies;
  const inputs = {};
  const settings = h("div", { class: "settings" }, P.settings.map((s) => {
    const inp = s.type === "bool" ? h("select", {}, h("option", { value: "true", selected: !!s.value }, "On"), h("option", { value: "false", selected: !s.value }, "Off"))
      : h("input", { type: "number", min: s.min, max: s.max, value: s.value });
    inputs[s.path] = inp;
    return fld(SETTING_LABEL[s.path] || s.path, inp, `Default ${s.type === "bool" ? (s.default ? "On" : "Off") : s.default}${s.type === "int" ? ` · range ${s.min}–${s.max}` : ""}`);
  }));
  const saveSettings = h("button", { class: "abtn primary", onclick: async () => {
    const body = Object.fromEntries(Object.entries(inputs).map(([k, el]) => [k, el.value]));
    await adminApi("/api/admin/policies/settings", { method: "PUT", body });
    toast("Global guardrails saved. They apply to the next checkout.", "ok", 3000); route();
  } }, ico("check", 16), "Save guardrails");
  const rules = P.rules.length ? P.rules.map((r) => {
    const sw = h("input", { type: "checkbox", checked: r.enabled });
    sw.addEventListener("change", async () => { await adminApi(`/api/admin/policies/${r.id}`, { method: "PUT", body: { enabled: sw.checked } }); toast(`${r.name} ${sw.checked ? "enabled" : "disabled"}`, "ok", 1800); });
    return h("div", { class: "rule" }, h("span", { class: "r-ic" }, ico(RULE_ICON[r.type] || "policy", 18)),
      h("div", { class: "grow" }, h("b", {}, r.name), h("div", { class: "small muted" }, ruleText(r, P)),
        h("div", { class: "row wrap", style: "margin-top:4px" }, h("span", { class: "badge " + ACTION_BADGE[r.action] }, ACTION_LABEL[r.action]), scopeBadge(r))),
      h("label", { class: "switch", title: "On / off" }, sw, h("span")),
      h("button", { class: "abtn sm", onclick: () => editRule(r) }, ico("edit", 14), "Edit"));
  }) : [h("div", { class: "empty" }, "No custom rules yet.")];
  view.replaceChildren(
    h("div", { class: "grid2" },
      card("Custom rules", "Checked by the Guardian on every checkout, after the shopper's own limits. Shown in the policy trace on the approval sheet.",
        h("div", { class: "toolbar", style: "margin-bottom:6px" }, h("button", { class: "abtn primary", onclick: () => editRule(null) }, ico("plus", 16), "New rule")), ...rules),
      simulatorCard()),
    card("Global guardrails", "Platform-wide defaults from policy.yaml. Changes are validated, clamped to safe ranges and written to the audit log.", settings,
      h("div", { class: "toolbar", style: "margin-top:14px" }, saveSettings)));
}

function ruleText(r, P) {
  const p = r.params || {};
  const dl = (id) => ((P.departments || []).find((d) => d.id === id) || { label: P.subcategories[id] || id }).label;
  switch (r.type) {
    case "order_value_above": return `When an order total is above ${inr(p.amount)}`;
    case "item_price_above": return `When any item costs more than ${inr(p.amount)}`;
    case "category_block": return `When the order has products from ${(p.categories || []).map(dl).join(", ")}`;
    case "brand_block": return `When the order has products from ${(p.brands || []).join(", ")}`;
    case "max_quantity": return `When more than ${p.qty} of one item is ordered`;
    case "quiet_hours": return `When ordering between ${String(p.start).padStart(2, "0")}:00 and ${String(p.end).padStart(2, "0")}:00`;
    case "new_account": return `When an account younger than ${p.days} days orders above ${inr(p.amount)}`;
    default: return r.description || r.type;
  }
}
function scopeBadge(r) {
  const s = r.scope || {};
  if ((s.customers || []).length) return h("span", { class: "badge" }, `${s.customers.length} shopper(s)`);
  if ((s.tiers || []).length) return h("span", { class: "badge" }, `${s.tiers.join(", ")} tier`);
  return h("span", { class: "badge" }, "All shoppers");
}

function editRule(rule) {
  const P = A.policies;
  const r = Object.assign({ type: "order_value_above", params: {}, action: "REQUIRE_STEP_UP", name: "", description: "", enabled: true, scope: {} }, rule || {});
  const st = { cats: new Set((r.params || {}).categories || []), ids: new Set((r.scope || {}).customers || []), tiers: new Set((r.scope || {}).tiers || []) };
  const name = h("input", { value: r.name, maxlength: "60", placeholder: "e.g. Big-ticket review" });
  const type = h("select", {}, Object.entries(P.rule_types).map(([k, v]) => h("option", { value: k, selected: k === r.type }, v)));
  const action = h("select", {}, P.actions.map((k) => h("option", { value: k, selected: k === r.action }, ACTION_LABEL[k])));
  const params = h("div", { class: "fgrid" });
  let inp = {};
  const drawParams = () => {
    inp = {};
    const p = r.params || {};
    const num = (k, label, v) => { inp[k] = h("input", { type: "number", value: p[k] ?? v }); return fld(label, inp[k]); };
    const t = type.value;
    if (t === "order_value_above" || t === "item_price_above") params.replaceChildren(num("amount", "Amount (₹)", 20000));
    else if (t === "max_quantity") params.replaceChildren(num("qty", "Maximum quantity", 3));
    else if (t === "quiet_hours") params.replaceChildren(num("start", "From hour (0-23)", 23), num("end", "Until hour (0-23)", 6));
    else if (t === "new_account") params.replaceChildren(num("days", "Account younger than (days)", 7), num("amount", "Order above (₹)", 10000));
    else if (t === "brand_block") { inp.brands = h("input", { value: (p.brands || []).join(", "), placeholder: "Comma-separated, e.g. Sonique, Generic" }); params.replaceChildren(h("div", { class: "span2" }, fld("Brands", inp.brands))); }
    else if (t === "category_block") {
      const box = h("div", { class: "checks" });
      const d = () => box.replaceChildren(...P.departments.map((x) => h("label", { class: st.cats.has(x.id) ? "on" : "", onclick: (e) => { e.preventDefault(); st.cats.has(x.id) ? st.cats.delete(x.id) : st.cats.add(x.id); d(); } }, x.label)));
      d();
      params.replaceChildren(h("div", { class: "span2" }, fld("Departments", box)));
    }
  };
  type.addEventListener("change", () => { r.params = {}; drawParams(); });
  drawParams();
  const scopeBox = h("div", {});
  const drawScope = () => scopeBox.replaceChildren(
    h("div", { class: "section-t" }, "Applies to"),
    h("div", { class: "checks" }, ["new", "silver", "gold", "platinum"].map((t) => h("label", { class: st.tiers.has(t) ? "on" : "", onclick: (e) => { e.preventDefault(); st.tiers.has(t) ? st.tiers.delete(t) : st.tiers.add(t); drawScope(); } }, cap(t) + " tier"))),
    h("div", { class: "checks", style: "margin-top:6px" }, A.users.users.filter((u) => u.role === "shopper").map((u) =>
      h("label", { class: st.ids.has(u.id) ? "on" : "", onclick: (e) => { e.preventDefault(); st.ids.has(u.id) ? st.ids.delete(u.id) : st.ids.add(u.id); drawScope(); } }, u.name))),
    h("small", { class: "muted" }, "Nothing selected = every shopper."));
  drawScope();
  const err = h("div", { class: "err", hidden: true });
  const save = h("button", { class: "abtn primary", onclick: async () => {
    err.hidden = true;
    const t = type.value;
    const prm = Object.fromEntries(Object.entries(inp).map(([k, el]) => [k, el.value]));
    if (t === "category_block") prm.categories = [...st.cats];
    const body = { type: t, name: name.value, action: action.value, params: prm, enabled: r.enabled, scope: { customers: [...st.ids], tiers: [...st.tiers] } };
    try {
      await adminApi(r.id ? `/api/admin/policies/${r.id}` : "/api/admin/policies", { method: r.id ? "PUT" : "POST", body });
      toast("Policy saved. Try it in the simulator.", "ok", 2500); closeDrawer(); await refreshHeader(); route();
    } catch (e) { err.textContent = e.message; err.hidden = false; }
  } }, ico("check", 16), r.id ? "Save rule" : "Create rule");
  const del = r.id ? h("button", { class: "abtn danger", onclick: async () => { if (!confirm("Delete this rule?")) return; await adminApi(`/api/admin/policies/${r.id}`, { method: "DELETE" }); closeDrawer(); await refreshHeader(); route(); } }, ico("trash", 16), "Delete") : null;
  openDrawer(r.id ? `Edit rule: ${r.name}` : "New policy rule", h("div", { style: "display:flex;flex-direction:column;gap:14px" },
    h("div", { class: "fgrid" }, fld("Rule name", name), fld("When", type), h("div", { class: "span2" }, fld("Then", action, "Block outright, send to a person, or ask the shopper for a passcode / approval."))),
    h("div", { class: "section-t" }, "Condition"), params, scopeBox, err),
    h("div", { class: "row grow" }, del, h("span", { class: "grow" }), h("button", { class: "abtn", onclick: closeDrawer }, "Cancel"), save));
}

function simulatorCard() {
  const P = A.policies;
  const shoppers = A.users.users.filter((u) => u.role === "shopper");
  const who = h("select", {}, shoppers.map((u) => h("option", { value: u.id }, u.name)));
  const agent = h("select", {}, A.agents.agents.map((a) => h("option", { value: a.id }, `${a.icon} ${a.name}`)));
  const sub = h("select", {}, Object.entries(P.subcategories).map(([k, v]) => h("option", { value: k }, v)));
  const amount = h("input", { type: "number", value: "12000" });
  const qty = h("input", { type: "number", value: "1", min: "1" });
  const brand = h("input", { placeholder: "Brand (optional)" });
  const hour = h("input", { type: "number", min: "0", max: "23", placeholder: "now" });
  const newAddr = h("select", {}, h("option", { value: "" }, "Address used before"), h("option", { value: "1" }, "New address"));
  const out = h("div", {});
  const run = async () => {
    try {
      const r = await adminApi("/api/admin/policies/simulate", { method: "POST", body: { customer_id: who.value, agent_id: agent.value, subcategory: sub.value,
        amount: amount.value, qty: qty.value, brand: brand.value, hour: hour.value, new_address: !!newAddr.value } });
      out.replaceChildren(h("div", { class: "decision " + r.decision }, ico(r.blocked ? "close" : "check", 18), `${cap(r.decision.toLowerCase())} · ${inr(r.total)} for ${r.customer} via ${r.agent}`),
        h("div", { class: "trace" }, r.trace.map((t) => h("div", {}, h("span", { class: "badge " + ({ ALLOW: "ok", DENY: "bad", ESCALATE: "warn", REQUIRE_STEP_UP: "info", REQUIRE_APPROVAL: "brand", REQUIRE_KYC: "warn" }[t.outcome] || "") }, t.outcome),
          h("span", { class: "grow" }, h("span", { class: "mono tiny muted" }, t.rule), h("br"), t.message)))));
    } catch (e) { out.replaceChildren(h("div", { class: "err" }, e.message)); }
  };
  return card("Policy simulator", "Dry-run the Guardian for a hypothetical order. Nothing is stored or charged.",
    h("div", { class: "fgrid" }, fld("Shopper", who), fld("Agent", agent), fld("Category", sub), fld("Order total (₹)", amount), fld("Quantity", qty), fld("Brand", brand),
      fld("Hour of day", hour), fld("Delivery address", newAddr)),
    h("div", { class: "toolbar", style: "margin-top:12px" }, h("button", { class: "abtn dark", onclick: run }, ico("play", 14), "Run simulation")), out);
}

// ------------------------------------------------------------------------ shoppers & guardrails
async function pageUsers(view) {
  A.users = await adminApi("/api/admin/users");
  const users = A.users.users;
  let q = A.keep.usersQ || "", filter = A.keep.usersF || "all";
  const body = h("tbody");
  const draw = () => {
    const list = users.filter((u) => (filter === "all" || (filter === "created" ? u.created_by : filter === "staff" ? u.role === "admin" : u.role === "shopper"))
      && (!q || (u.name + " " + (u.email || "") + " " + (u.city || "")).toLowerCase().includes(q)));
    body.replaceChildren(...(list.length ? list.map((u) => {
      const g = u.guardrails || {};
      const pctM = g.monthly_limit ? Math.min(100, Math.round(100 * u.month_spend / g.monthly_limit)) : 0;
      return h("tr", { class: "click", onclick: () => editUser(u) },
        h("td", {}, h("div", { class: "who" }, h("span", { class: "avatar " + avClass(u.id) }, u.avatar), h("div", {}, h("b", {}, u.name, u.created_by ? h("span", { class: "badge ok", style: "margin-left:6px" }, "New") : null), h("small", {}, u.email || "")))),
        h("td", {}, u.role === "admin" ? h("span", { class: "badge brand" }, "Operator") : u.city || "–"),
        h("td", {}, h("span", { class: "badge" }, cap(u.tier || "–")), " ", u.kyc_verified ? h("span", { class: "badge ok" }, "KYC ✓") : h("span", { class: "badge warn" }, "No KYC")),
        h("td", {}, u.orders), h("td", {}, inr(u.spend)),
        h("td", {}, u.role === "shopper" ? h("div", {}, h("div", { class: "meter" + (pctM > 80 ? " hot" : "") }, h("i", { style: `width:${pctM}%` })), h("small", { class: "muted" }, `${inr(u.month_spend)} of ${inr(g.monthly_limit)}`)) : "–"),
        h("td", { class: "small" }, u.role === "shopper" ? `${inr(g.per_order_limit)} / order · passcode ≥ ${inr(g.step_up_threshold)}` : "–"),
        h("td", {}, h("button", { class: "abtn sm", onclick: (e) => { e.stopPropagation(); editUser(u); } }, ico("sliders", 14), "Guardrails")));
    }) : [h("tr", {}, h("td", { colspan: "8", class: "empty" }, "No shoppers match."))]));
  };
  const search = h("input", { class: "search-in", placeholder: "Search by name, email or city", value: A.keep.usersRaw || "" });
  search.addEventListener("input", () => { A.keep.usersRaw = search.value; q = A.keep.usersQ = search.value.toLowerCase(); draw(); });
  const seg = h("div", { class: "seg" });
  const drawSeg = () => seg.replaceChildren(...[["all", "All"], ["shopper", "Shoppers"], ["created", "Created"], ["staff", "Operators"]].map(([k, l]) =>
    h("button", { class: filter === k ? "on" : "", onclick: () => { filter = A.keep.usersF = k; drawSeg(); draw(); } }, l)));
  drawSeg();
  draw();
  view.replaceChildren(card("Shopper profiles", `${users.filter((u) => u.role === "shopper").length} shoppers. Click a row to change their tier, identity check and spending guardrails.`,
    h("div", { class: "toolbar", style: "margin-bottom:12px" }, search, seg, h("span", { class: "grow" }), h("button", { class: "abtn primary", onclick: () => newUser() }, ico("plus", 16), "New shopper")),
    h("div", { class: "tbl" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["Shopper", "City", "Tier", "Orders", "Lifetime spend", "This month", "Guardrails", ""].map((x) => h("th", {}, x)))), body))));
}

function guardrailFields(g, depts) {
  const f = {
    per_order_limit: h("input", { type: "number", value: g.per_order_limit || 15000, step: "500" }),
    monthly_limit: h("input", { type: "number", value: g.monthly_limit || 50000, step: "1000" }),
    step_up_threshold: h("input", { type: "number", value: g.step_up_threshold || 10000, step: "500" }),
    auto_approve_replenishment_max: h("input", { type: "number", value: g.auto_approve_replenishment_max ?? 1500, step: "100" }),
  };
  const blocked = new Set(g.blocked_categories || []);
  const box = h("div", { class: "checks" });
  const draw = () => box.replaceChildren(...depts.map((d) => h("label", { class: blocked.has(d.id) ? "on" : "", onclick: (e) => { e.preventDefault(); blocked.has(d.id) ? blocked.delete(d.id) : blocked.add(d.id); draw(); } }, d.label)));
  draw();
  const el = h("div", { style: "display:flex;flex-direction:column;gap:12px" },
    h("div", { class: "fgrid" }, fld("Per-order limit (₹)", f.per_order_limit, "Checkout above this is blocked"), fld("Monthly limit (₹)", f.monthly_limit, "Total spend cap per calendar month"),
      fld("Passcode above (₹)", f.step_up_threshold, "One-time passcode needed at or above this"), fld("Auto-approve refills up to (₹)", f.auto_approve_replenishment_max, "Standing orders below this run without asking")),
    fld("Departments the agent may NOT buy from", box));
  el.values = () => Object.assign(Object.fromEntries(Object.entries(f).map(([k, v]) => [k, Number(v.value)])), { blocked_categories: [...blocked] });
  el.setBudget = (per, month, step) => { f.per_order_limit.value = per; f.monthly_limit.value = month; f.step_up_threshold.value = step; };
  return el;
}

async function editUser(u) {
  if (!A.overview) await refreshHeader();
  const depts = A.overview.catalog.departments;
  const tier = h("select", {}, A.users.tiers.concat(u.role === "admin" ? ["staff"] : []).map((t) => h("option", { value: t, selected: u.tier === t }, cap(t))));
  const kyc = h("select", {}, h("option", { value: "1", selected: !!u.kyc_verified }, "Verified"), h("option", { value: "", selected: !u.kyc_verified }, "Not verified"));
  const name = h("input", { value: u.name });
  const persona = h("input", { value: u.persona || "" });
  const gr = u.role === "shopper" ? guardrailFields(u.guardrails || {}, depts) : null;
  const err = h("div", { class: "err", hidden: true });
  const save = h("button", { class: "abtn primary", onclick: async () => {
    try {
      await adminApi(`/api/admin/users/${u.id}`, { method: "PUT", body: { name: name.value, tier: tier.value, kyc_verified: !!kyc.value, persona: persona.value, guardrails: gr ? gr.values() : undefined } });
      toast(`${name.value} updated`, "ok", 2000); closeDrawer(); route();
    } catch (e) { err.textContent = e.message; err.hidden = false; }
  } }, ico("check", 16), "Save");
  const del = u.created_by ? h("button", { class: "abtn danger", onclick: async () => { if (!confirm(`Delete ${u.name}? Their orders stay in the audit log.`)) return; await adminApi(`/api/admin/users/${u.id}`, { method: "DELETE" }); toast("Shopper deleted", "ok", 2000); closeDrawer(); await refreshHeader(); route(); } }, ico("trash", 16), "Delete") : null;
  openDrawer(u.name, h("div", { style: "display:flex;flex-direction:column;gap:14px" },
    h("div", { class: "who" }, h("span", { class: "avatar " + avClass(u.id), style: "width:48px;height:48px;font-size:16px" }, u.avatar),
      h("div", {}, h("b", {}, u.name), h("small", {}, [u.email, u.city, u.pincode].filter(Boolean).join(" · ")),
        h("div", { class: "tiny muted" }, `${u.orders} orders · ${inr(u.spend)} lifetime` + (u.created_at ? ` · created ${fmtTime(u.created_at)} by ${u.created_by === "self" ? "sign-up" : u.created_by}` : "")))),
    h("div", { class: "fgrid" }, fld("Name", name), fld("Persona", persona), fld("Loyalty tier", tier), fld("Identity (KYC)", kyc, "Needed for age-restricted items")),
    gr ? h("div", { class: "section-t" }, "Spending guardrails") : null, gr,
    u.role === "shopper" ? h("div", { class: "small muted" }, `Favourite brands: ${((u.preferences || {}).favorite_brands || []).join(", ") || "–"} · avoids: ${((u.preferences || {}).avoid_brands || []).join(", ") || "–"}`) : null,
    err), h("div", { class: "row grow" }, del, h("span", { class: "grow" }), h("button", { class: "abtn", onclick: closeDrawer }, "Cancel"), save));
}

async function newUser() {
  if (!A.overview) await refreshHeader();
  const depts = A.overview.catalog.departments;
  const v = {};
  const inp = (k, attrs = {}) => (v[k] = h("input", Object.assign({ name: k }, attrs)));
  const style = h("select", {}, Object.entries(A.users.styles).map(([k, l]) => h("option", { value: k }, l)));
  const budget = h("select", {}, A.users.budgets.map((b) => h("option", { value: b, selected: b === "50000" }, inr(b) + " a month")));
  const role = h("select", {}, h("option", { value: "shopper" }, "Shopper"), h("option", { value: "admin" }, "Operator (console access)"));
  const kyc = h("select", {}, h("option", { value: "" }, "Not verified"), h("option", { value: "1" }, "Verified"));
  const gr = guardrailFields({ per_order_limit: 20000, monthly_limit: 50000, step_up_threshold: 10000, auto_approve_replenishment_max: 1500 }, depts);
  const BUD = { 10000: [5000, 10000, 3000], 25000: [10000, 25000, 5000], 50000: [20000, 50000, 10000], 100000: [50000, 100000, 15000], 250000: [100000, 250000, 25000] };
  budget.addEventListener("change", () => gr.setBudget(...BUD[budget.value]));
  const err = h("div", { class: "err", hidden: true });
  const save = h("button", { class: "abtn primary", onclick: async () => {
    err.hidden = true;
    try {
      const body = Object.assign(Object.fromEntries(Object.entries(v).map(([k, el]) => [k, el.value])),
        { style: style.value, monthly_budget: budget.value, role: role.value, kyc_verified: !!kyc.value });
      const u = await adminApi("/api/admin/users", { method: "POST", body });
      if (u.role === "shopper") await adminApi(`/api/admin/users/${u.id}`, { method: "PUT", body: { guardrails: gr.values() } });
      toast(`${u.name} created. They appear on the store's sign-in page.`, "ok", 3500); closeDrawer(); await refreshHeader(); route();
    } catch (e) { err.textContent = e.message; err.hidden = false; }
  } }, ico("check", 16), "Create shopper");
  openDrawer("New shopper profile", h("div", { style: "display:flex;flex-direction:column;gap:14px" },
    h("div", { class: "fgrid" }, fld("Full name", inp("name", { placeholder: "e.g. Rohan Das" })), fld("Email", inp("email", { placeholder: "optional" })),
      fld("Mobile", inp("phone", { placeholder: "10-digit mobile" })), fld("PIN code", inp("pincode", { placeholder: "6 digits" })),
      h("div", { class: "span2" }, fld("Address", inp("line1", { placeholder: "Flat / house no., street, area" }))), fld("City", inp("city")), fld("State", inp("state")),
      fld("Shopping style", style, "Sets preferences and conversation starters"), fld("Monthly budget", budget), fld("Role", role), fld("Identity (KYC)", kyc)),
    h("div", { class: "section-t" }, "Spending guardrails"), gr, err), h("div", { class: "row grow" }, h("span", { class: "grow" }), h("button", { class: "abtn", onclick: closeDrawer }, "Cancel"), save));
}

// ------------------------------------------------------------------------ catalog
async function pageCatalog(view) {
  const { departments, info } = await adminApi("/api/admin/catalog");
  const total = departments.reduce((n, d) => n + d.count, 0);
  view.replaceChildren(
    h("div", { class: "kpis" }, kpi("box", total.toLocaleString("en-IN"), "Products live", "c1"), kpi("grid", departments.reduce((n, d) => n + d.subcategories.length, 0), "Categories"),
      kpi("globe", (info.amazon_in || 0).toLocaleString("en-IN"), "Amazon.in listings (imported)", "c3"), kpi("bag", info.dummyjson || 0, "Bundled DummyJSON products")),
    card("Where the products come from", null,
      h("p", { class: "small" }, "The store ships with 177 real products (DummyJSON, with photos and reviews). On a computer with internet, ",
        h("code", { class: "mono" }, "python -m cartpilot.data.import_catalog"), " adds real Amazon.in listings (photos, ₹ prices, ratings and, for 1,465 of them, customer reviews) until every category has up to 100 products. ",
        "Restart the server afterwards; the demo database re-seeds itself.")),
    h("div", { class: "dept-cards" }, departments.map((d) => { const mx = Math.max(1, ...d.subcategories.map((s) => s.count));
      return card(d.label, `${d.count} products in ${d.subcategories.length} categories`, ...d.subcategories.map((s) =>
        h("div", { class: "hbar" }, h("span", {}, s.label), h("span", { class: "track" }, h("i", { style: `width:${100 * s.count / mx}%` })), h("b", {}, s.count)))); })));
}

// ------------------------------------------------------------------------ inventory (Seller Central style)
async function pageInventory(view) {
  const k = A.keep.inv || (A.keep.inv = { q: "", sub: "", status: "" });
  const qs = new URLSearchParams({ q: k.q, sub: k.sub, status: k.status });
  const data = await adminApi("/api/admin/inventory?" + qs);
  const WH = Object.keys(data.warehouses);
  const reload = () => route({ soft: true });
  const stat = { out: ["Out of stock", "bad"], low: ["Low stock", "warn"], ok: ["In stock", "good"] };
  const adjust = async (sku, wh, units, mode = "add") => {
    try { await adminApi(`/api/admin/inventory/${sku}/stock`, { method: "POST", body: { warehouse: wh, units, mode } });
      toast(`${sku}: ${mode === "add" ? (units > 0 ? "+" : "") + units : "set to " + units} units at ${wh}`, "ok", 2200); reload(); }
    catch (e) { toast(e.message, "bad"); }
  };
  const search = h("input", { class: "inp", placeholder: "Search name, brand or SKU", value: k.q });
  let t; search.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { k.q = search.value; reload(); }, 300); });
  const subSel = h("select", { class: "inp" }, h("option", { value: "" }, "All categories"),
    data.subcategories.map((x) => h("option", { value: x.id, selected: x.id === k.sub }, x.label)));
  subSel.onchange = () => { k.sub = subSel.value; reload(); };
  const chips = h("div", { class: "row" }, [["", "All"], ["out", `Out of stock · ${data.kpi.out}`], ["low", `Low stock · ${data.kpi.low}`], ["ok", "Healthy"]].map(([v, l]) =>
    h("button", { class: "abtn sm" + (k.status === v ? " primary" : ""), onclick: () => { k.status = v; reload(); } }, l)));

  const row = (r) => {
    const wh = h("select", { class: "inp sm" }, WH.map((w) => h("option", { value: w }, `${w} · ${r.stock[w] || 0}`)));
    const n = h("input", { class: "inp sm", type: "number", min: 1, value: 25, style: "width:70px" });
    return h("tr", { class: "inv-" + r.status },
      h("td", {}, h("div", { class: "inv-prod" }, r.image ? h("img", { src: r.image, alt: "", loading: "lazy", onerror: (e) => e.target.remove() }) : h("span", { class: "inv-ph" }, ico("box", 16)),
        h("div", {}, h("b", {}, r.name), h("div", { class: "small muted" }, `${r.sku} · ${r.sub_label} · ${r.rating}★`)))),
      h("td", {}, h("span", { class: "badge " + stat[r.status][1] }, stat[r.status][0])),
      h("td", { class: "num" }, h("b", {}, r.units.toLocaleString("en-IN")),
        h("div", { class: "inv-wh" }, WH.map((w) => h("span", { title: data.warehouses[w].city, class: (r.stock[w] || 0) ? "" : "zero" }, `${w} ${r.stock[w] || 0}`)))),
      h("td", { class: "num" }, r.sold_30d, h("div", { class: "small muted" }, r.days_cover === null ? "no recent sales" : `${r.days_cover} days cover`)),
      h("td", { class: "num" }, h("button", { class: "linkish", title: "Edit price", onclick: () => editPrice(r) }, inr(r.price)), h("div", { class: "small muted" }, "MRP " + inr(r.mrp))),
      h("td", {}, h("div", { class: "row nowrap" },
        h("button", { class: "abtn sm", onclick: () => adjust(r.sku, wh.value, 10) }, "+10"),
        h("button", { class: "abtn sm", onclick: () => adjust(r.sku, wh.value, 50) }, "+50"),
        wh, n, h("button", { class: "abtn sm primary", onclick: () => adjust(r.sku, wh.value, Number(n.value) || 0) }, "Add"),
        h("button", { class: "abtn sm danger", title: "Set this warehouse to 0", onclick: () => adjust(r.sku, wh.value, 0, "set") }, "Zero"))));
  };
  const editPrice = (r) => {
    const price = h("input", { class: "inp", type: "number", value: r.price }), mrp = h("input", { class: "inp", type: "number", value: r.mrp });
    const save = h("button", { class: "abtn primary", onclick: async () => {
      try { await adminApi(`/api/admin/inventory/${r.sku}/price`, { method: "POST", body: { price: Number(price.value), mrp: Number(mrp.value) } });
        closeDrawer(); toast("Price updated. The negotiation floor moved with it.", "ok"); reload(); } catch (e) { toast(e.message, "bad"); } } }, "Save price");
    openDrawer("Price · " + r.name, h("div", {}, fld("Selling price (₹)", price), fld("MRP (₹)", mrp, "Discount shown to shoppers = 1 − price ÷ MRP"),
      h("p", { class: "small muted" }, "Open carts and checkouts keep the price they were signed with; new ones use this price.")),
      h("div", { class: "row" }, h("span", { class: "grow" }), h("button", { class: "abtn", onclick: closeDrawer }, "Cancel"), save));
  };
  const planBtn = h("button", { class: "abtn primary", onclick: async () => {
    const { plan } = await adminApi("/api/admin/inventory/plan?sub=" + encodeURIComponent(k.sub));
    if (!plan.length) { toast("Nothing needs restocking right now.", "ok"); return; }
    const units = plan.reduce((n, x) => n + x.units, 0), cost = plan.reduce((n, x) => n + x.cost_estimate, 0);
    const apply = h("button", { class: "abtn primary", onclick: async () => {
      apply.disabled = true; const r = await adminApi("/api/admin/inventory/plan", { method: "POST", body: { items: plan } });
      closeDrawer(); toast(`Restocked ${r.restocked} products (+${r.units.toLocaleString("en-IN")} units)`, "ok"); reload(); } }, `Approve plan · +${units.toLocaleString("en-IN")} units`);
    openDrawer("AI restock plan", h("div", {},
      h("p", { class: "small" }, "The inventory agent looked at every out-of-stock and low-stock product, last 30 days of sales and stock per warehouse. ",
        "It proposes 30 days of cover (at least 20 units), sent to the emptiest warehouse. Nothing changes until you approve."),
      h("div", { class: "kpis" }, kpi("box", plan.length, "Products"), kpi("grid", units.toLocaleString("en-IN"), "Units"), kpi("bag", inr(cost), "Est. purchase cost", "c3")),
      h("div", { class: "tbl" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["Product", "Why", "Warehouse", "Units"].map((x) => h("th", {}, x)))),
        h("tbody", {}, plan.slice(0, 150).map((x) => h("tr", {}, h("td", {}, h("b", { class: "small" }, x.name), h("div", { class: "small muted" }, x.sku)),
          h("td", { class: "small" }, x.why), h("td", {}, x.warehouse), h("td", { class: "num" }, "+" + x.units))))))),
      h("div", { class: "row" }, h("span", { class: "grow" }), h("button", { class: "abtn", onclick: closeDrawer }, "Cancel"), apply), true);
  } }, ico("bot", 16), "AI restock plan");
  const bulkBtn = h("button", { class: "abtn", disabled: !k.sub, title: k.sub ? "" : "Pick a category first", onclick: () => {
    const wh = h("select", { class: "inp" }, WH.map((w) => h("option", { value: w }, `${w} · ${data.warehouses[w].city}`)));
    const n = h("input", { class: "inp", type: "number", value: 20, min: 1 });
    const label = (data.subcategories.find((x) => x.id === k.sub) || {}).label;
    openDrawer("Bulk restock · " + label, h("div", {}, fld("Warehouse", wh), fld("Units to add to EVERY product", n)),
      h("div", { class: "row" }, h("span", { class: "grow" }), h("button", { class: "abtn", onclick: closeDrawer }, "Cancel"),
        h("button", { class: "abtn primary", onclick: async () => {
          try { const r = await adminApi("/api/admin/inventory/bulk", { method: "POST", body: { sub: k.sub, warehouse: wh.value, units: Number(n.value) } });
            closeDrawer(); toast(`Added ${r.units.toLocaleString("en-IN")} units across ${r.restocked} ${label}`, "ok"); reload(); } catch (e) { toast(e.message, "bad"); } } }, "Restock all")));
  } }, ico("box", 16), "Bulk restock category");

  view.replaceChildren(
    h("div", { class: "kpis" }, kpi("box", data.kpi.skus.toLocaleString("en-IN"), "Products (SKUs)", "c1"), kpi("grid", data.kpi.units.toLocaleString("en-IN"), "Units on hand"),
      kpi("bag", inr(data.kpi.value), "Inventory value", "c3"), kpi("flame", data.kpi.out, "Out of stock", data.kpi.out ? "c4" : ""), kpi("clock", data.kpi.low, "Low stock (< 10 or < 7 days)")),
    card("Inventory", `${data.total.toLocaleString("en-IN")} products · sorted by urgency (out → low → healthy, best sellers first)`,
      h("div", { class: "row inv-tools" }, search, subSel, h("span", { class: "grow" }),
        h("button", { class: "abtn ai", onclick: listingDrawer }, ico("camera", 16), "Add product from photo"), bulkBtn, planBtn), chips,
      h("div", { class: "tbl" }, h("table", { class: "t inv" }, h("thead", {}, h("tr", {}, ["Product", "Status", "Units by warehouse", "Sold 30d", "Price", "Restock"].map((x) => h("th", {}, x)))),
        h("tbody", {}, data.rows.map(row)))),
      data.total > data.rows.length ? h("p", { class: "small muted" }, `Showing the first ${data.rows.length}. Search or pick a category to narrow.`) : null),
    await holdsCard());
}

// ------------------------------------------------------------------------ ML model lab
const ML_COLOR = { popularity: "#64748b", content: "#16a34a", assoc: "#5b3df5", markov: "#0ea5e9", bpr: "#db2777", price: "#f59e0b", hybrid: "#0f1111" };
async function pageML(view, data) {
  data = data || await adminApi("/api/admin/ml");
  const st = data.stats, M = data.metrics.models;
  const names = Object.fromEntries(data.models.map((m) => [m.id, m]));
  const best = Object.entries(M).filter(([k]) => k !== "hybrid").sort((a, b) => b[1].ndcg - a[1].ndcg)[0];
  const lift = best ? Math.round((M.hybrid.ndcg / Math.max(best[1].ndcg, 1e-6) - 1) * 100) : 0;
  const bar = (v, max, color) => h("div", { class: "ml-bar" }, h("span", { style: `width:${Math.max(2, Math.round(v / max * 100))}%;background:${color}` }));
  const maxN = Math.max(...Object.values(M).map((x) => x.hr));
  const metricRows = Object.entries(M).sort((a, b) => a[1].ndcg - b[1].ndcg).map(([k, v]) => h("tr", { class: k === "hybrid" ? "ml-win" : "" },
    h("td", {}, h("div", { class: "row nowrap" }, h("i", { class: "ml-dot", style: `background:${ML_COLOR[k]}` }), h("b", {}, names[k] ? names[k].name : k)),
      h("div", { class: "small muted" }, names[k] ? names[k].what : "")),
    h("td", { class: "num" }, v.hr.toFixed(3), bar(v.hr, maxN, ML_COLOR[k])), h("td", { class: "num" }, v.ndcg.toFixed(3)), h("td", { class: "num" }, v.mrr.toFixed(3))));
  const maxW = Math.max(...data.weights.map((w) => Math.abs(w.weight)));
  const weights = data.weights.slice().sort((a, b) => b.weight - a.weight).map((w) => h("div", { class: "ml-w" },
    h("span", { class: "small" }, w.feature.replace(/_/g, " ")),
    h("div", { class: "ml-wtrack" }, h("span", { class: w.weight < 0 ? "neg" : "pos", style: `width:${Math.round(Math.abs(w.weight) / maxW * 50)}%;background:${w.weight < 0 ? "#e11d48" : ML_COLOR[w.model] || "#5b3df5"}` })),
    h("b", { class: "small num" }, (w.weight > 0 ? "+" : "") + w.weight.toFixed(2))));
  const loss = data.bpr_loss, lo = Math.min(...loss), hi = Math.max(...loss);
  const pts = loss.map((v, i) => `${(i / Math.max(1, loss.length - 1)) * 220},${60 - ((v - lo) / Math.max(1e-6, hi - lo)) * 52 - 4}`).join(" ");
  const retrain = h("button", { class: "abtn primary", onclick: async () => {
    retrain.disabled = true; retrain.textContent = "Training…";
    try { const d = await adminApi("/api/admin/ml/retrain", { method: "POST" }); toast(`Retrained in ${d.stats.seconds}s on ${d.stats.sessions.toLocaleString("en-IN")} sessions (${d.stats.real_orders} real orders)`, "ok"); await pageML(view, d); }
    catch (e) { toast(e.message, "bad"); retrain.disabled = false; }
  } }, ico("refresh", 16), "Retrain now");
  // playground
  const inp = h("input", { class: "inp grow", placeholder: "SKUs in the basket, e.g. CAM-801, SHO-803", value: A.keep.mlSkus || "" });
  const out = h("div", {});
  const run = async () => {
    A.keep.mlSkus = inp.value;
    const skus = inp.value.split(/[\s,]+/).filter(Boolean);
    if (!skus.length) { out.replaceChildren(h("p", { class: "small muted" }, "Type one or more SKUs (Inventory shows them).")); return; }
    out.replaceChildren(h("div", { class: "loading" }, h("span", { class: "spinner" }), "Scoring…"));
    try {
      const r = await adminApi("/api/admin/ml/try", { method: "POST", body: { skus } });
      if (!r.items.length) { out.replaceChildren(h("p", { class: "small muted" }, "No recommendations: check the SKUs.")); return; }
      const F = Object.keys(r.items[0].features);
      out.replaceChildren(h("p", { class: "small" }, "Basket: ", r.basket.map((b) => `${b.name} (${b.kind})`).join(" + ")),
        h("div", { class: "tbl" }, h("table", { class: "t ml-play" }, h("thead", {}, h("tr", {}, h("th", {}, "Recommendation"), h("th", {}, "Score"), F.map((f) => h("th", { class: "num" }, f.replace(/_/g, " "))))),
          h("tbody", {}, r.items.map((it) => h("tr", {}, h("td", {}, h("b", { class: "small" }, it.name), h("div", { class: "small muted" }, `${it.sku} · ${inr(it.price)} · ${it.why}`)),
            h("td", { class: "num" }, it.score.toFixed(2)), F.map((f) => h("td", { class: "num small" + (it.features[f] > 0.5 ? " ml-hot" : "") }, it.features[f].toFixed(2)))))))));
    } catch (e) { out.replaceChildren(h("div", { class: "err" }, e.message)); }
  };
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });

  view.replaceChildren(
    h("div", { class: "kpis" },
      kpi("grid", st.products.toLocaleString("en-IN"), "Products the models rank", "c1"),
      kpi("users", st.sessions.toLocaleString("en-IN"), `Training sessions (${st.sim_users.toLocaleString("en-IN")} shoppers)`),
      kpi("box", st.real_orders, "Real orders (weighted ×3)", "c3"),
      kpi("clock", st.seconds + "s", "Training time · pure Python"),
      kpi("trend", (lift > 0 ? "+" : "") + lift + "%", "Hybrid NDCG@10 vs best single model", lift > 0 ? "c2" : "")),
    card("Offline evaluation", `Held-out shoppers (every 5th simulated shopper never seen in training). ${data.metrics.cases} next-item predictions, each ranked against ${data.metrics.candidates - 1} sampled negatives (19 from the same category, 30 from others).`,
      h("div", { class: "tbl" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["Model", "Hit rate @10", "NDCG @10", "MRR"].map((x, i) => h("th", { class: i ? "num" : "" }, x)))), h("tbody", {}, metricRows))),
      h("p", { class: "small muted" }, "Kind-level models (rules, Markov, BPR) cannot tell two items of the same kind apart; price fit and content cannot tell which kind comes next. The ranker learns to combine them, which is why it wins.")),
    h("div", { class: "grid2" },
      card("What the ranker learned", `Logistic regression on ${data.ranker_rows.toLocaleString("en-IN")} examples (next item = 1, sampled items = 0). Positive = pushes an item up.`,
        h("div", { class: "ml-ws" }, weights),
        h("p", { class: "small muted" }, "A negative content weight is expected: shoppers rarely buy a second item that is almost the same as the one in their cart.")),
      card("BPR matrix factorisation", `k = 8 latent factors over category × price tier · ${loss.length} epochs of SGD`,
        (() => { const d = h("div", { class: "ml-loss" }); d.innerHTML = `<svg viewBox="0 0 220 60" preserveAspectRatio="none" width="100%" height="100%"><polyline points="${pts}" fill="none" stroke="#db2777" stroke-width="2.5"/></svg>`; return d; })(),
        h("div", { class: "row between small muted" }, h("span", {}, `loss ${loss[0]}`), h("span", {}, `→ ${loss[loss.length - 1]}`)),
        h("p", { class: "small" }, "Shopper DNA on the storefront projects each shopper onto these factors and compares them with the archetype centroids:"),
        h("div", { class: "row wrap" }, data.personas.map((p) => h("span", { class: "badge brand" }, `${p.emoji} ${p.label}`))))),
    h("div", { class: "grid2" },
      card("Strongest association rules", "If a basket has X it also has Y. Lift > 1 means more often than chance.",
        h("div", { class: "tbl" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["If", "Then", "Confidence", "Lift"].map((x, i) => h("th", { class: i > 1 ? "num" : "" }, x)))),
          h("tbody", {}, data.rules.map((r) => h("tr", {}, h("td", { class: "small" }, r.if), h("td", { class: "small" }, r.then), h("td", { class: "num" }, Math.round(r.confidence * 100) + "%"), h("td", { class: "num" }, h("b", {}, r.lift + "×")))))))),
      card("Markov chain: what shoppers buy next", "Most likely next category after each one (top by traffic).",
        h("div", { class: "tbl" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["After", "Next", "P(next)", "Transitions"].map((x, i) => h("th", { class: i > 1 ? "num" : "" }, x)))),
          h("tbody", {}, data.transitions.map((r) => h("tr", {}, h("td", { class: "small" }, r.from), h("td", { class: "small" }, r.to), h("td", { class: "num" }, Math.round(r.p * 100) + "%"), h("td", { class: "num" }, r.n)))))))),
    card("Playground", "Score any basket and see every feature the ranker used.", h("div", { class: "row" }, inp, h("button", { class: "abtn primary", onclick: run }, "Recommend")), out),
    await semanticCard(),
    h("div", { class: "row" }, h("span", { class: "small muted grow" }, `Trained ${st.trained_at} · ${st.train_sessions.toLocaleString("en-IN")} train / ${st.test_sessions.toLocaleString("en-IN")} test sessions · ${st.interactions.toLocaleString("en-IN")} interactions. Simulated sessions come from shopper archetypes; real orders are added on every retrain.`), retrain));
  if (inp.value) run();
}

// ------------------------------------------------------------------------ audit log
async function pageAudit(view) {
  const [audit, verify] = await Promise.all([adminApi("/api/admin/audit?limit=150"), adminApi("/api/admin/audit/verify")]);
  let q = A.keep.auditQ || "";
  const body = h("tbody");
  const draw = () => body.replaceChildren(...audit.entries.filter((a) => !q || (a.actor + " " + a.action + " " + JSON.stringify(a.data)).toLowerCase().includes(q)).map((a) =>
    h("tr", {}, h("td", { class: "mono small" }, a.seq), h("td", { class: "small" }, fmtTime(a.ts)), h("td", {}, h("span", { class: "badge" }, a.actor)),
      h("td", {}, h("b", { class: "small" }, a.action)), h("td", { class: "small muted", style: "max-width:520px;word-break:break-word" }, JSON.stringify(a.data).slice(0, 220)),
      h("td", { class: "hash" }, a.hash.slice(0, 12) + "…"))));
  const search = h("input", { class: "search-in", placeholder: "Filter: e.g. policy, agent.created, cust_arjun", value: A.keep.auditRaw || "" });
  search.addEventListener("input", () => { A.keep.auditRaw = search.value; q = A.keep.auditQ = search.value.toLowerCase(); draw(); });
  draw();
  view.replaceChildren(card("Tamper-evident ledger", "Each entry stores the hash of the previous one, so editing history breaks the chain.",
    h("div", { class: "toolbar", style: "margin-bottom:12px" }, search, h("span", { class: "grow" }),
      h("span", { class: "badge " + (verify.ok ? "ok" : "bad") }, ico(verify.ok ? "shieldCheck" : "shield", 13), verify.message)),
    h("div", { class: "tbl" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["#", "Time", "Actor", "Action", "Data", "Hash"].map((x) => h("th", {}, x)))), body))));
}

// ------------------------------------------------------------------------ simulation
async function pageSim(view) {
  const out = h("pre", { class: "out", hidden: true });
  const show = (res) => { out.hidden = false; out.textContent = JSON.stringify(res, null, 1); };
  view.replaceChildren(
    card("Move store time forward", "Deliveries progress, run-out alerts fire and standing orders (open mandates) place autonomous refills.",
      h("div", { class: "toolbar" },
        h("button", { class: "abtn", onclick: async () => { show(await adminApi("/api/admin/clock", { method: "POST", body: { days: 1 } })); toast("Clock advanced 1 day", "ok", 2000); refreshHeader(); } }, ico("clock", 16), "+1 day"),
        h("button", { class: "abtn", onclick: async () => { show(await adminApi("/api/admin/clock", { method: "POST", body: { days: 7 } })); toast("Clock advanced 7 days", "ok", 2000); refreshHeader(); } }, ico("clock", 16), "+7 days"),
        h("button", { class: "abtn dark", onclick: async () => { show(await adminApi("/api/admin/worker/tick", { method: "POST" })); toast("Background agents ran", "ok", 2000); } }, ico("play", 14), "Run background agents now")), out),
    card("Agent-ready endpoints", "What other AI agents and search engines can read from this store.",
      h("div", { class: "toolbar" },
        h("a", { class: "abtn", href: "/.well-known/agent-commerce.json", target: "_blank" }, "Agent manifest"),
        h("a", { class: "abtn", href: "/feeds/products.jsonld", target: "_blank" }, "JSON-LD catalog"),
        h("a", { class: "abtn", href: "/.well-known/jwks.json", target: "_blank" }, "JWKS keys"),
        h("a", { class: "abtn", href: "/api/openapi.json", target: "_blank" }, "OpenAPI"))));
}

// ------------------------------------------------------------------------ boot
document.addEventListener("DOMContentLoaded", async () => {
  hydrateIcons(document);
  $("scrim").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
  $("refresh").addEventListener("click", async () => { await refreshHeader(); route(); });
  window.addEventListener("hashchange", route);
  try {
    if (!adminToken) {
      const res = await api("/api/login", { method: "POST", body: { persona: "ops_admin" } });
      adminToken = res.token;
      sessionStorage.setItem("cp_admin_token", adminToken);
      A.me = res.profile;
    } else {
      try { A.me = await adminApi("/api/me"); } catch (e) {
        const res = await api("/api/login", { method: "POST", body: { persona: "ops_admin" } });
        adminToken = res.token; sessionStorage.setItem("cp_admin_token", adminToken); A.me = res.profile;
      }
    }
    $("operator").replaceChildren(h("span", { class: "avatar " + avClass(A.me.id) }, A.me.avatar), h("div", {}, h("b", {}, A.me.name.replace(/\s*\(.*\)/, "")), h("small", {}, "Operations reviewer")));
    await refreshHeader();
    route();
    setInterval(adminSync, 1000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) adminSync(); });
  } catch (e) {
    sessionStorage.removeItem("cp_admin_token");
    $("view").replaceChildren(h("div", { class: "err" }, "Could not load the console: " + e.message));
  }
});
