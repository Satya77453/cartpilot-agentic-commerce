/* Operations console additions: photo -> listing studio, live inventory holds + "8 buyers, 1 unit" race,
   Agent protocols (ACP) console, semantic search tester. Loaded after admin.js (uses h, ico, inr, adminApi, card, kpi,
   fld, openDrawer, closeDrawer, toast, route). */
"use strict";

// ------------------------------------------------------------------ photo -> listing
function shrinkImage(file, max = 1024) {
  return new Promise((resolve, reject) => {
    // read as a data: URL (the page's Content-Security-Policy allows data: images, not blob:)
    const img = new Image();
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Could not read that file."));
    reader.onload = () => { img.src = reader.result; };
    img.onload = () => {
      const k = Math.min(1, max / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      const g = c.getContext("2d");
      g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height);
      g.drawImage(img, 0, 0, c.width, c.height);
      resolve(c.toDataURL("image/jpeg", 0.85));
    };
    img.onerror = () => reject(new Error("That file is not an image."));
    reader.readAsDataURL(file);
  });
}

function listingDrawer() {
  const file = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp", class: "inp" });
  const hint = h("input", { class: "inp", maxlength: "200", placeholder: "Optional hint, e.g. 'steel bottle, 1 litre'" });
  const out = h("div", { class: "lst-out" });
  const go = h("button", { class: "abtn primary", onclick: async () => {
    if (!file.files[0]) { toast("Choose a photo first", "bad"); return; }
    go.disabled = true;
    out.replaceChildren(h("div", { class: "loading" }, h("span", { class: "spinner" }), "Reading the photo and drafting the listing…"));
    try {
      const data = await shrinkImage(file.files[0]);
      const d = await adminApi("/api/admin/listing/draft", { method: "POST", body: { image: data, mime: "image/jpeg", filename: file.files[0].name, hint: hint.value } });
      out.replaceChildren(listingForm(d));
    } catch (e) { out.replaceChildren(h("div", { class: "err" }, e.message)); }
    go.disabled = false;
  } }, ico("wand", 16), "Draft listing with AI");
  openDrawer("Add a product from a photo", h("div", {},
    h("p", { class: "small muted" }, "Upload one product photo. The vision model drafts the title, brand, kind, attributes, highlights and description. ",
      "The store then checks it against its own data: price guidance from real prices of that kind, a duplicate check and listing rules. You edit and publish."),
    fld("Product photo", file), fld("Hint (optional)", hint), h("div", { class: "row" }, go), out),
    h("div", { class: "small muted" }, "Photos are resized in your browser before upload."), true);
}

function listingForm(d) {
  const v = (x) => (x === null || x === undefined ? "" : String(x));
  const name = h("input", { class: "inp", value: v(d.name), maxlength: "120" });
  const brand = h("input", { class: "inp", value: v(d.brand), maxlength: "40" });
  const kind = h("select", { class: "inp" }, d.kinds.map((k) => h("option", { value: k.id, selected: k.id === d.subcategory }, k.label)));
  const price = h("input", { class: "inp", type: "number", value: d.price });
  const mrp = h("input", { class: "inp", type: "number", value: d.mrp });
  const units = h("input", { class: "inp", type: "number", value: d.units, min: 0 });
  const wh = h("select", { class: "inp" }, (d.warehouses || []).map((w) => h("option", { value: w.id, selected: w.id === d.warehouse }, `${w.id} · ${w.city}`)));
  const hl = h("textarea", { class: "inp", rows: 4 }, (d.highlights || []).join("\n"));
  const desc = h("textarea", { class: "inp", rows: 3 }, v(d.description));
  const attrs = Object.entries(d.attributes || {});
  const g = d.price_guidance || {};
  const conf = Math.round((d.confidence || 0) * 100);
  const pub = h("button", { class: "abtn primary", onclick: async () => {
    pub.disabled = true;
    try {
      const r = await adminApi("/api/admin/listing/publish", { method: "POST", body: {
        token: d.token, source: d.source, name: name.value, brand: brand.value, subcategory: kind.value, price: Number(price.value),
        mrp: Number(mrp.value), units: Number(units.value), warehouse: wh.value, attributes: d.attributes, tags: d.tags,
        highlights: hl.value.split("\n").map((x) => x.trim()).filter(Boolean), description: desc.value } });
      closeDrawer();
      toast(`Published ${r.sku} · searchable now · ${Number(units.value)} units at ${wh.value}`, "ok", 4000);
      route({ soft: true });
    } catch (e) { toast(e.message, "bad", 5000); pub.disabled = false; }
  } }, ico("check", 16), "Publish listing");
  return h("div", { class: "lst-form" },
    h("div", { class: "lst-top" },
      h("img", { src: d.image, alt: "Uploaded product", class: "lst-img" }),
      h("div", { class: "grow" },
        h("div", { class: "row" }, h("span", { class: "badge " + (d.source === "vision" ? "brand" : "warn") }, d.source === "vision" ? "Read by vision model" : "Offline guess"),
          h("span", { class: "small muted" }, `confidence ${conf}%`)),
        d.note ? h("p", { class: "small warn-text" }, d.note) : null,
        attrs.length ? h("div", { class: "row wrap" }, attrs.map(([k2, v2]) => h("span", { class: "badge" }, `${k2.replace(/_/g, " ")}: ${v2}`))) : null,
        g.median ? h("div", { class: "lst-guide" }, h("b", { class: "small" }, `Price guidance from ${g.count} listed ${(d.kinds.find((k) => k.id === d.subcategory) || {}).label || ""}`),
          h("div", { class: "lst-range" }, ["p10", "p25", "median", "p75", "p90"].map((q) => h("span", {}, h("small", {}, q === "median" ? "median" : q), inr(g[q]))))) : null,
        d.duplicates.length ? h("div", { class: "lst-dup" }, h("b", { class: "small" }, "⚠ Possible duplicate:"),
          d.duplicates.map((x) => h("div", { class: "small" }, `${x.sku} · ${x.name} · ${inr(x.price)} (similarity ${x.similarity})`))) : null)),
    h("div", { class: "grid2" }, fld("Title", name), fld("Brand", brand), fld("Product kind", kind), fld("Stock", h("div", { class: "row" }, units, wh)),
      fld("Selling price (₹)", price), fld("MRP (₹)", mrp)),
    fld("Highlights (one per line)", hl), fld("Description", desc),
    h("ul", { class: "lst-checks" }, d.checks.map((c) => h("li", { class: c.ok ? "ok" : (c.warn_only ? "warn" : "bad") }, c.ok ? "✓ " : (c.warn_only ? "! " : "✗ "), c.label))),
    h("div", { class: "row" }, h("span", { class: "grow" }), h("button", { class: "abtn", onclick: closeDrawer }, "Cancel"), pub));
}

// ------------------------------------------------------------------ inventory holds + race demo
async function holdsCard() {
  const box = h("div", {});
  const out = h("div", { class: "race-out" });
  const n = h("input", { class: "inp sm", type: "number", value: 8, min: 2, max: 32, style: "width:64px" });
  const run = h("button", { class: "abtn primary", onclick: async () => {
    run.disabled = true;
    out.replaceChildren(h("div", { class: "loading" }, h("span", { class: "spinner" }), `${n.value} shoppers press Buy at the same instant…`));
    try {
      const r = await adminApi("/api/admin/holds/race", { method: "POST", body: { buyers: Number(n.value) } });
      out.replaceChildren(
        h("div", { class: "race-head" }, r.image ? h("img", { src: r.image, alt: "" }) : null,
          h("div", { class: "grow" }, h("b", {}, r.name), h("div", { class: "small muted" }, `${r.units} unit left · ${r.buyers} simultaneous checkouts · same reserve() code path as real checkout, run on a copy`)),
          h("span", { class: "badge " + (r.oversold ? "bad" : "good") }, r.verdict)),
        h("div", { class: "race-lanes" }, r.results.map((x) => h("div", { class: "lane " + (x.won ? "won" : "lost") },
          h("span", { class: "who" }, `Buyer ${x.buyer}`), h("span", { class: "bar", style: `--d:${Math.min(1, x.at_ms / Math.max(1, r.results[r.results.length - 1].at_ms))}` }),
          h("span", { class: "res" }, x.won ? "🏆 got it" : "sold out"), h("span", { class: "tiny muted" }, `${x.at_ms} ms · ${x.message}`)))));
    } catch (e) { out.replaceChildren(h("div", { class: "err" }, e.message)); }
    run.disabled = false;
  } }, ico("flame", 16), "Run the race");
  const draw = async () => {
    let d;
    try { d = await adminApi("/api/admin/holds"); } catch (e) { box.replaceChildren(h("div", { class: "err" }, e.message)); return; }
    box.replaceChildren(
      d.holds.length ? h("div", { class: "tbl" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["Held for", "What", "Units", "Expires in", ""].map((x) => h("th", {}, x)))),
        h("tbody", {}, d.holds.map((x) => h("tr", {},
          h("td", {}, h("b", {}, x.owner), h("div", { class: "small muted" }, `${x.label} · ${x.ref}`)),
          h("td", { class: "small" }, x.lines.map((l) => `${l.sku} ×${l.qty} @ ${l.wh}`).join(", ")),
          h("td", { class: "num" }, x.units),
          h("td", { class: "num" }, `${Math.floor(x.seconds_left / 60)}:${String(x.seconds_left % 60).padStart(2, "0")}`),
          h("td", {}, h("button", { class: "abtn sm danger", onclick: async () => { await adminApi(`/api/admin/holds/${x.ref}/release`, { method: "POST" }); toast("Released - units back on sale", "ok"); draw(); } }, "Release")))))))
        : h("p", { class: "small muted" }, "No active holds. When a shopper (or an external agent over ACP) reaches checkout, the units are held here for 10 minutes."));
  };
  await draw();
  return card("Inventory holds", "Units reserved by open checkouts. Other shoppers see stock minus holds, so the last unit can never be sold twice.",
    box, h("div", { class: "race-box" }, h("div", { class: "row" }, h("b", { class: "grow" }, "Concurrency demo: one unit left, many buyers"), n, run),
      h("p", { class: "small muted" }, "Starts N threads that wait at one barrier and then all try to reserve the last unit at once. The hold book's lock makes check-and-reserve atomic."),
      out));
}

// ------------------------------------------------------------------ Agent protocols (ACP)
function jsonBox(obj) { return h("pre", { class: "json" }, JSON.stringify(obj, null, 2)); }

async function pageProtocols(view) {
  const d = await adminApi("/api/admin/acp");
  const who = h("select", { class: "inp" }, [["cust_priya", "Priya"], ["cust_arjun", "Arjun"], ["cust_meera", "Meera"]].map(([v, l]) => h("option", { value: v }, l)));
  const sku = h("input", { class: "inp", placeholder: "SKU (blank = a popular item under ₹3,000)" });
  const express = h("input", { type: "checkbox" });
  const transcript = h("div", { class: "acp-steps" });
  const run = h("button", { class: "abtn primary", onclick: async () => {
    run.disabled = true;
    transcript.replaceChildren(h("div", { class: "loading" }, h("span", { class: "spinner" }), "External agent is calling the ACP endpoints…"));
    try {
      let s = sku.value.trim().toUpperCase();
      if (!s) {
        const inv = await adminApi("/api/admin/inventory?status=ok");
        const pick = inv.rows.filter((r) => r.price < 3000 && r.price > 300 && r.units > 5).sort((a, b) => b.reviews - a.reviews)[0];
        s = pick ? pick.sku : inv.rows[0].sku;
      }
      const r = await adminApi("/api/admin/acp/demo", { method: "POST", body: { customer: who.value, sku: s, qty: 1, express: express.checked } });
      transcript.replaceChildren(...r.steps.map((st, i) => {
        const res = st.response || {};
        const total = (res.totals || []).find((t) => t.type === "total");
        const errs = (res.messages || []).filter((m) => m.type === "error");
        const infos = (res.messages || []).filter((m) => m.type === "info");
        return h("div", { class: "acp-step" + (errs.length ? " err" : "") },
          h("div", { class: "acp-n" }, i + 1),
          h("div", { class: "grow" },
            h("div", { class: "row" }, h("b", { class: "grow" }, st.title), h("span", { class: "badge" }, st.who)),
            h("div", { class: "mono small" }, `${st.method} ${st.path} → ${st.status}`),
            h("div", { class: "row wrap" },
              res.status ? h("span", { class: "badge " + (res.status === "completed" ? "good" : res.status === "ready_for_payment" ? "brand" : "") }, res.status) : null,
              total ? h("span", { class: "badge" }, `total ${inr(total.amount / 100)} (${total.amount} paise)`) : null,
              res.order ? h("span", { class: "badge good" }, `order ${res.order.id}`) : null,
              res.id && String(res.id).startsWith("vt_") ? h("span", { class: "badge brand" }, `token ${res.id.slice(0, 8)}… · max ${inr(res.metadata.max_amount / 100)}`) : null,
              errs.map((m) => h("span", { class: "badge bad" }, `${m.code}: ${m.content}`)),
              infos.map((m) => h("span", { class: "small muted" }, m.content))),
            h("details", {}, h("summary", { class: "small" }, "Request / response JSON"), h("div", { class: "grid2" }, jsonBox(st.request || {}), jsonBox(res)))));
      }), r.webhook ? h("div", { class: "acp-step hook" }, h("div", { class: "acp-n" }, "↯"), h("div", { class: "grow" },
        h("b", {}, "Webhook to the agent platform: " + r.webhook.event.type), h("div", { class: "mono small" }, `Signature: ${r.webhook.signature} (HMAC-SHA256)`), jsonBox(r.webhook.event))) : null);
    } catch (e) { transcript.replaceChildren(h("div", { class: "err" }, e.message)); }
    run.disabled = false;
  } }, ico("play", 16), "Run ACP checkout as an external agent");
  view.replaceChildren(
    card("Agentic Commerce Protocol (ACP)", `Lets outside AI agents (e.g. a ChatGPT-style shopping agent) buy here through a standard API instead of scraping pages. Spec version ${d.api_version}.`,
      h("div", { class: "acp-flow" }, ["Create session", "Add address → stock held", "Pick delivery", "Shopper grants one-time token (amount + session bound)", "Agent completes → order + webhook"].map((x, i) =>
        h("span", { class: "acp-chip" }, h("b", {}, i + 1), x))),
      h("div", { class: "small muted" }, "Same guardrails as CartPilot's own agents: inventory holds, spending limits, step-up amounts refused to agents (requires_3ds), signed mandates, single-use tokens, idempotency keys."),
      h("div", { class: "row wrap", style: "margin-top:10px" }, fld("Shopper", who), fld("Product", sku), h("label", { class: "row small" }, express, "Express delivery"), run),
      transcript),
    card("Endpoints", "All amounts in minor units (paise). Bearer auth; Idempotency-Key and Request-Id are echoed back.",
      h("div", { class: "mono small acp-eps" }, d.endpoints.map((e) => h("div", {}, e)))),
    card("Recent sessions", `${d.sessions.length} most recent`,
      d.sessions.length ? h("div", { class: "tbl" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["Session", "Shopper", "Agent", "Status", "Total", "Order"].map((x) => h("th", {}, x)))),
        h("tbody", {}, d.sessions.map((s) => h("tr", {}, h("td", { class: "mono small" }, s.id), h("td", {}, s.customer), h("td", { class: "small" }, s.agent),
          h("td", {}, h("span", { class: "badge " + (s.status === "completed" ? "good" : s.status === "canceled" ? "" : "brand") }, s.status)),
          h("td", { class: "num" }, s.total ? inr(s.total) : "–"), h("td", {}, s.order || "–"))))))
        : h("p", { class: "small muted" }, "No ACP sessions yet. Run the demo above.")));
}

// ------------------------------------------------------------------ semantic search tester (ML lab)
async function semanticCard() {
  const inp = h("input", { class: "inp", placeholder: "Describe a need, e.g. something to keep my tea hot", value: "something to keep my tea hot" });
  const out = h("div", {});
  const go = async () => {
    out.replaceChildren(h("div", { class: "loading" }, h("span", { class: "spinner" }), "Searching…"));
    try {
      const r = await adminApi("/api/admin/semantic?q=" + encodeURIComponent(inp.value));
      const st = r.stats || {};
      out.replaceChildren(
        h("div", { class: "row wrap" }, st.products ? [h("span", { class: "badge" }, `${st.products.toLocaleString("en-IN")} listings`), h("span", { class: "badge" }, `${st.vocabulary} terms`),
          h("span", { class: "badge" }, `${st.dimensions} dimensions`), h("span", { class: "badge" }, `${Math.round(st.variance_explained * 100)}% variance kept`), h("span", { class: "badge" }, `built in ${st.seconds}s`)]
          : h("span", { class: "badge warn" }, st.error || "building…")),
        r.understood ? h("p", { class: "small" }, "Need understood: ", h("b", {}, r.understood.need), " → ", h("code", {}, r.understood.expanded)) : h("p", { class: "small muted" }, "No need-pattern fired; embeddings + keywords only."),
        Object.keys(r.neighbours || {}).length ? h("div", { class: "small" }, h("b", {}, "Nearest words in the learned space: "),
          Object.entries(r.neighbours).map(([w, ns]) => h("div", {}, h("code", {}, w), " → ", ns.length ? ns.join(", ") : h("span", { class: "muted" }, "(not in catalogue vocabulary)")))) : null,
        h("div", { class: "sem-results" }, (r.results || []).map((p) => h("div", { class: "sem-r" }, p.image ? h("img", { src: p.image, alt: "" }) : null,
          h("div", {}, h("b", { class: "small" }, p.name), h("div", { class: "tiny muted" }, `${p.sku} · ${inr(p.price)} · ${p.rating}★`))))));
    } catch (e) { out.replaceChildren(h("div", { class: "err" }, e.message)); }
  };
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  go();
  return card("Semantic search", "Need → product concepts + LSA embeddings (TF-IDF → randomized SVD) learned from the catalogue, fused with BM25 keyword relevance.",
    h("div", { class: "row" }, inp, h("button", { class: "abtn primary", onclick: go }, "Search")), out);
}
