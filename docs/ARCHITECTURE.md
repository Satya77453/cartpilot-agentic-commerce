# CartPilot · Solution architecture & workflow

## 1. Design principles

1. **LLM proposes, code verifies.** The model understands intent, plans and explains. Deterministic code checks
   constraints, prices, policy and signatures.
2. **Agents can act but cannot pay.** No agent has a payment tool. Money moves only after the shopper signs a mandate on
   the Trusted Surface, or under a standing (open) mandate the shopper signed earlier.
3. **Least privilege.** Each agent sees only the tools in its scope (`config/policy.yaml`). External MCP clients act for
   exactly one authenticated shopper.
4. **Explainable by default.** Every plan, hand-off, tool call, policy rule and guardrail is traced live and recorded in a
   hash-chained audit ledger.
5. **Degrade gracefully, spend carefully.** Token, step and tool budgets apply, with a circuit breaker and a
   deterministic fallback mode.

## 2. Components

| Layer | Component | Responsibility |
|---|---|---|
| Experience | Shopper web app (`web/index.html` + `store.js`) | Storefront (search, filters, compare, cart, orders, Subscribe & Save), ChatGPT-style assistant with chat history, tool picker and per-answer activity log, shopper-controlled connectors, spending controls, Trusted Surface approval |
| | Ops console (`web/admin.html`) | Human review queue, KPIs, audit-ledger verification, simulation clock |
| API | `server.py` (App Service) | REST + Server-Sent Events, auth, rate limiting, CSP, MCP endpoint, discovery docs |
| Agents | Orchestrator | Plans which agents act (structured JSON output), hands off and stops chains on failure |
| | Search & Discovery | Turns intent into structured constraints, searches, relaxes only soft preferences, presents 1-3 verified picks |
| | Cart & Negotiation | Cart operations, best-coupon optimisation, agent-to-agent negotiation (max 3 rounds) |
| | Merchant agent | Sell-side negotiation policy bounded by a hidden per-SKU margin floor; signs price quotes |
| | Checkout | Obtains a merchant-signed checkout, runs Guardian policy, requests approval (buy-now or whole cart) |
| | Post-purchase | Tracking, delays, cancellations, returns/refunds, damaged items, subscriptions, run-out forecast, spend |
| | Replenishment (background) | Human-not-present reorders under open mandates; asks the shopper when constraints are not met |
| Tools | Tool registry + MCP server | 25 commerce tools with JSON schemas, shared by in-house agents and any MCP client |
| Trust | Guardian | Policy-as-code: limits, consent, step-up, KYC, blocked categories, tool scopes, refund thresholds |
| | Mandate service | Ed25519 JWS: merchant checkout, closed checkout/payment mandates, open mandates, JWKS |
| | Payment processor (mock) | Verifies signatures, hash binding, amount, payee, instrument, expiry, replay, open-mandate constraints; idempotent |
| | Verifier | Re-checks every recommended product against hard constraints |
| | Prompt Shield | Local injection detector + optional Azure AI Content Safety Prompt Shields; sanitises tool data |
| | Privacy | Redacts PII before text reaches the LLM, logs and audit |
| | Audit ledger | Hash chain; `verify()` detects edits or deletions |
| Data | SQLite document store | Live catalog of real products (177 DummyJSON items bundled + ~1,400 Amazon.in listings after the one-time import) or the benchmark catalog (192 fictional products for evaluation); simulated inventory in 5 warehouses, shoppers, orders, subscriptions, tickets |
| AI | Azure OpenAI gpt-5.4-mini | Planning (JSON schema), tool calling, explanations |

## 3. Human-present purchase (one sentence → one approval)

```mermaid
sequenceDiagram
  actor S as Shopper
  participant O as Orchestrator
  participant SA as Search agent
  participant CA as Cart agent
  participant CO as Checkout agent
  participant M as Merchant / Guardian
  participant TS as Trusted Surface
  participant P as Payment processor
  S->>O: "Buy an air fryer ≥4 L under ₹7,000 by tomorrow"
  O->>O: plan: search → cart($top) → checkout($top)
  O->>SA: hand-off
  SA->>SA: LLM → search_catalog(structured constraints)
  SA->>SA: present_products → verifier re-checks each SKU
  O->>CA: add top verified SKU
  O->>CO: buy-now checkout
  CO->>M: create_checkout
  M-->>CO: merchant-signed checkout (EdDSA) + policy trace
  CO->>TS: request_user_approval
  TS-->>S: approval card (items, total, policy checks, OTP if required)
  S->>TS: Approve (+ passcode)
  TS->>TS: sign closed Checkout + Payment mandates (shopper key)
  TS->>P: checkout_jwt + mandates
  P->>P: verify signatures, hash, amount, payee, expiry, replay
  P-->>S: captured → order + timeline + effort saved
```

## 4. Human-not-present replenishment

```mermaid
sequenceDiagram
  actor S as Shopper
  participant PP as Post-purchase agent
  participant TS as Trusted Surface
  participant R as Replenishment agent
  participant P as Payment processor
  S->>PP: "Set up a monthly refill of the green tea I bought"
  PP->>TS: create_subscription (pending authorisation)
  S->>TS: Authorise → OPEN mandate signed by shopper (SKU, max ₹, interval, max occurrences, instrument)
  Note over R: on the due date (worker tick)
  R->>R: build checkout, Guardian checks open-mandate constraints + auto-approve limit
  alt within constraints
    R->>P: closed mandates signed by AGENT key referencing open mandate
    P->>P: verify open mandate (shopper sig) + constraints + occurrences
    P-->>S: notification "Auto-reordered …"
  else price above cap / over limit
    R-->>S: notification "Approve refill?" (human-present checkout)
  end
```

## 5. Trust model (AP2-inspired)

| Artefact | Signed by | Binds | Verified by |
|---|---|---|---|
| Checkout JWT | Merchant key | line items, prices, totals, shipping, expiry (15 min) | Payment processor |
| Closed checkout mandate | Shopper key (Trusted Surface) or agent key (with open mandate) | `checkout_hash = sha256(checkout_jwt)` | Processor |
| Payment mandate | Same signer | transaction id (= checkout hash), amount in minor units, payee, instrument | Processor |
| Open mandate | Shopper key | allowed SKUs, max amount, instrument, payee, recurrence, max occurrences | Processor + Guardian |
| Price quote | Merchant key | negotiated amount for an exact basket, 15-min expiry | Cart/checkout |
| Payment receipt | Processor key | payment id, amount, checkout hash, mandate ids | Audit |

Keys are Ed25519, derived from `MANDATE_SIGNING_SEED` (Key Vault in Azure) and published at
`/.well-known/jwks.json`. In production, shopper keys would live on-device (passkeys/FIDO) and merchant keys in an HSM.

## 6. Agent runtime

* OpenAI-compatible Chat Completions with function calling (Azure OpenAI v1 API, or OpenAI/OpenRouter).
* Orchestrator uses **structured outputs** (strict JSON schema), with a `json_object` fallback.
* Tool loop: max 6 steps per agent, max 14 tool calls per turn, per-session token budget.
* Tool results are wrapped as `<tool_data untrusted='true'>` (spotlighting). Product text is sanitised first.
* **Grounding check:** ₹ amounts and order ids in an answer must appear in this turn's tool results. Otherwise the
  answer is replaced with a deterministic summary of what the tools returned. Side effects are never re-executed.
* **Fallback:** on LLM error, circuit-breaker trip or budget exhaustion, the same agent runs its deterministic path
  through the same tools, so the trace, guardrails and audit stay identical.

## 6b. Live agent mode (UI hints on tool events)

Every tool call is traced (`Tracer.event("tool", …)`). `agents/base.py::ui_hint()` adds a small, PII-free `ui` field
describing what the storefront should show for that call: `search` (query, applied constraints, up to 8 product
cards), `view_product` (SKU, optional `reviews` section), `compare`, `present` (the shortlisted SKUs),
`cart_update`, `open_cart` (cart, coupon or negotiation), `checkout` (checkout id and total), `orders` (tool and
order id) and `subscriptions`. The events stream over SSE as they happen.

`web/live.js` queues these hints and plays them on the real pages (the run is shown in the assistant panel,
`web/pilot.js`, as a numbered step timeline with a clock): a ghost cursor moves to the element, a ripple marks
the click, the search box is typed into, the product drawer opens, the cart badge bumps. The queue can be paused,
advanced step by step, sped up or stopped (which aborts the stream; actions already executed on the server stay
done and are reported as such). New instructions typed or spoken while the agent works are queued and run next.
Because the hints come from the trace, any past answer can be replayed (*▶ Watch on store*). Nothing in the UI layer
can execute commerce actions on its own: payments still end on the Trusted Surface.

Voice uses the browser's Web Speech API (speech-to-text, `en-IN` or `hi-IN`) and `speechSynthesis` for spoken
replies; no audio reaches the CartPilot server. The page sends `Permissions-Policy: microphone=(self)` and a CSP that
allows images only from the two product-photo CDNs.

## 6c. Catalog packs

`catalog_spec.activate(pack)` swaps the taxonomy in place: `live` builds subcategory specs (brands, price range,
attribute vocabulary) from the real products in `data/live_catalog.py`; `benchmark` restores the fictional catalog used
by the golden evaluation. The live taxonomy is curated (45 categories in 10 departments). `import_amazon_in.py`
normalises the Amazon.in reviews dataset (prices, ratings, review splitting, spec extraction by regex, photo URLs) and
maps its category paths onto that taxonomy; `import_catalog.py` then fills every category up to 100 products from the
552k-listing Amazon.in dataset through the dataset viewer's `/filter` endpoint (one request per 100 rows, falling back
to `/search`), classifies titles with include/exclude rules, ranks by a rating × rating-count score with a per-brand
cap, and writes `data/real_catalog.json`. Older imports are re-mapped and one-item categories are dropped. The platform fingerprints the active pack and
re-seeds the demo database when it changes. Review summaries for real products (`commerce/reviews.py::real_reviews_for`)
count themes in the actual review text and never invent reviews.

## 6d. Operator studio (agents, policies, shoppers)

`studio.py` stores operator configuration in the key-value store and audits every change:

* **Agents** – `{name, icon, colour, tagline, instructions, skills, categories, max_order_value, starters, visibility,
  status}`. When a shopper chats with one (`agent_id` on `/api/chat`), the platform builds a turn-level agent profile:
  the orchestrator drops plan steps for skills the agent lacks; `BaseAgent.call_tool` refuses tools outside the union
  of the skills' Guardian scopes and products outside its departments, and filters search results to them; the LLM
  only sees the allowed tool schemas plus the instructions (appended after the platform rules); the agent's cap and
  scope travel with the checkout (`ToolContext.agent` → `build_checkout(meta)`) and the Guardian adds
  `agent.max_order_value` / `agent.category_scope` rules.
* **Policies** – tunable global settings (`Guardian.TUNABLE`, clamped to safe ranges and applied over `policy.yaml`) and
  custom rules (`order_value_above`, `item_price_above`, `category_block`, `brand_block`, `max_quantity`,
  `quiet_hours`, `new_account`) with an action and a scope, evaluated in `Guardian.evaluate_checkout` as
  `custom.<id>` entries of the policy trace. `/api/admin/policies/simulate` dry-runs the Guardian on a hypothetical
  order.
* **Shoppers** – self sign-up (`/api/signup`, rate-limited, validated address) and console-created profiles get a
  shopping style (preferences, starters), a demo card/UPI and guardrails derived from their monthly budget.

## 6e. Live sync (store and console)

- `GET /api/sync` returns one fingerprint per area a shopper sees: cart, orders (id, derived status, ETA, return),
  refills, notifications, profile (addresses, guardrails) and the agents they may use. `GET /api/admin/sync` does the
  same for the console: orders, shoppers, human-review queue, agents, policies, metrics, audit head and store clock.
- Both UIs poll once a second (paused while the tab is hidden) and redraw only the areas whose fingerprint changed,
  keeping scroll position, the open tab, expanded tracking timelines and search filters. Nothing is redrawn while
  the shopper is typing in a form or a drawer is open. Changed order cards are highlighted ("Updated just now").
- Each poll is a few milliseconds of SQLite reads; the endpoints are excluded from request logging.

## 6f. Search: named models and dictation slips

- `commerce/spoken.py` repairs common speech-to-text slips (e.g. "5 volt" → Fire-Boltt when the text is about a
  watch or earbuds; "one plus" → OnePlus) before search and before the agents read the message; every repair is
  reported ("Heard … as …") in the activity log and on the search page.
- `Catalog.name_terms()` finds model/series names in the query: words that are not descriptive (attribute values,
  synonyms, colours, materials…), not excluded by the shopper, and appear near the start of a small share of
  product names. Search then returns only that model (`name_terms` in the applied constraints; `name_any` for
  "A or B"), and the verifier rejects any pick that is a different model.

- Ranking (`Catalog.search`): 30% BM25 over the whole listing, 35% title coverage weighted by IDF (distinctive words
  count more), 20% Bayesian rating quality (rating × number of ratings), 10% discount; +0.15 when the listing is the
  kind of product the words name (`detect_sub`, a soft hint, never a filter); −0.4 for accessories (`accessory_like`
  title patterns such as "Case for …", "Cleaning kit", or an accessory subcategory) unless the shopper asked for one.
  Unknown words are corrected against the catalog vocabulary (Damerau–Levenshtein ≤ 1, ≤ 2 for long words) and
  reported as `spelling`. Glued model tokens ("Watch4") also match their word ("watch").
- If a named model has no product that meets the other requirements, `search_catalog` re-runs without the model lock
  and marks the result `relaxed`, so the agent shows the closest models and says they are not the one named. With no
  results at all, the Search agent shows a `near_misses` block: the closest products, each with the requirement it
  misses.

## 6g. Agent hand-off and conversation state

- Before an operator-defined agent runs, `Platform._handoff_for` checks the request against the agent's departments
  (via the detected subcategory) and skills (via the rule planner). If it is out of scope, the request goes to the
  specialist that covers the department with every needed skill (`_best_agent`), else to CartPilot. A second check
  after the run catches searches whose results were all outside the agent's departments (`agent_scope_filtered`
  flag) and retries once with the right agent. The response carries `handoff {from, to, reason}`; the UI switches the
  agent and shows the note; the trace and the audit ledger record it.
- `BaseAgent.state_text()` gives every LLM agent (and the planner) server facts: the last search with its
  requirements, what was shown, the product in focus, the cart and any pending approval. History is the last 10
  messages; an assistant turn that showed products is stored with a `[Shown: …]` line, so "the second one" and
  "cheaper" resolve correctly. Offline mode handles the same refinements in `SearchAgent._refine_offline`.
- `add_to_cart` is idempotent unless `increment=true`: buying something already in the cart does not add it again.

## 6h. Vouchers, Pay on Delivery and negotiation at checkout

- Vouchers (`commerce/pricing.py`): store-wide (AGENT5, SAVE300, WELCOME100, BULK8, ECO10, GOLD7) and department
  vouchers (TECH10, HOME12, STYLE15, GLOW10, FRESH75, PLAY10), so every product qualifies for at least one.
  `voucher_options` returns savings or the reason a voucher does not apply yet; `create_checkout` applies the best
  one unless the shopper removed it. `POST /api/approvals/{id}/voucher` changes it and the merchant re-signs.
- Pay on Delivery: a virtual `pm_cod` method for every shopper. Eligible when every item allows it
  (`cod_eligibility`: ≤ ₹50,000, not a prepaid-only category or seller) and the total is ≤ ₹50,000. The shopper still
  signs the checkout mandate; the payment is recorded as `due_on_delivery`, and cancelling refunds nothing.
- `POST /api/approvals/{id}/negotiate` runs the shopper agent ↔ merchant agent negotiation (≤ 3 rounds, honest
  justification only) on exactly the checkout's items, then re-signs the checkout at the agreed price. The merchant's
  hidden margin floor still caps every concession.

## 7. Tool catalogue (MCP)

| Phase | Tools |
|---|---|
| Discovery | `search_catalog`, `get_product`, `get_reviews`, `check_availability`, `compare_products` |
| Cart | `get_cart`, `add_to_cart` (idempotent unless `increment`), `update_cart_item`, `remove_from_cart`, `list_vouchers`, `apply_voucher`, `apply_best_coupon`, `negotiate_price` |
| Checkout | `list_addresses`, `list_payment_methods` (incl. Pay on Delivery), `create_checkout` (no payment) |
| Post-purchase | `list_orders`, `get_order`, `track_order`, `cancel_order`, `request_return`, `create_support_ticket`, `list_subscriptions`, `create_subscription`, `update_subscription`, `predict_runout`, `spending_summary`, `reorder_items` |
| Runtime-only (not MCP) | `present_products`, `ask_user`, `request_user_approval` |

MCP resources: catalog JSON-LD, governance policy, agent manifest. MCP prompt: `shop_for`.

## 8. Azure deployment

```mermaid
flowchart TB
  subgraph RG[Resource group · East US 2]
    WEB[App Service B1/F1<br/>Linux · Python 3.12] -->|managed identity<br/>Cognitive Services OpenAI User| AIS[Azure AI Services S0<br/>gpt-5.4-mini GlobalStandard]
    WEB -->|Key Vault references| KV[Key Vault standard<br/>signing seed · session secret · AI key]
    WEB -->|Prompt Shields| AIS
    WEB -->|diagnostic settings| LAW[Log Analytics<br/>1 GB/day cap]
    APPI[Application Insights] --> LAW
    UAMI[User-assigned identity] -.-> WEB
  end
  Shopper -->|HTTPS| WEB
  Agents[External MCP clients] -->|HTTPS /mcp| WEB
```

All services and SKUs are on the lab's allow-list. SQLite lives on App Service's persistent `/home` share. The
repository interface is narrow, so moving to Azure Cosmos DB or PostgreSQL Flexible Server is a contained change.
Production-scale extensions (not deployed, to respect the budget): Service Bus for order events, Logic Apps for
notifications, API Management in front of `/mcp`, Entra External ID for shoppers.

## 9. Key design decisions

| Decision | Alternatives | Reason |
|---|---|---|
| Custom, transparent agent runtime on Chat Completions | Agent framework SDKs | Full control of budgets, scopes, grounding and fallback; framework-agnostic via MCP |
| Lexical BM25 + constraint filters, LLM for query understanding | Vector search | Only GPT chat models are allowed in the lab; constraints must be exact, not "similar" |
| Standard-library HTTP server | FastAPI | 5 small dependencies → minimal supply-chain risk, fast cold start on F1/B1 |
| SQLite on `/home` | Cosmos DB / PostgreSQL | $0 data tier for a capstone; swappable repository |
| Ed25519 JWS mandates | HMAC | Asymmetric, publicly verifiable (JWKS), non-repudiable |


## Showcase and live discovery

The default showcase extends the bundled catalogue with reproducible products in data/showcase.py. The benchmark remains a separate process because catalogue vocabulary is activated at process level. The original live pack remains available for samples and approved imports.

The browser keeps the last twelve viewed SKUs per shopper and sends them with up to twenty saved IDs to the authenticated POST /api/recommendations route. The server adds that shopper’s cart. It excludes current, saved and viewed items, out-of-stock and age-restricted products, avoided brands, blocked departments and products above the per-order limit. It ranks by recency-weighted category interest, favourite brands, ratings, review count and discount. Brand and category caps diversify the shelf. The reason names the strongest individual activity signal for that category. This is a deterministic content-based recommender. It does not train on other customers.

The streaming search preview can show up to eight preliminary candidates. The final live board uses the actual verified products block. It preserves the original ranks and labels alternative models. Independent, read-only estimates compare the best voucher including standard delivery against no voucher. A shopper can sort, compare or request checkout for one specific SKU. Estimates do not reserve inventory. Checkout signs the final price and rechecks volatile facts before payment.

The launchers separate persistent showcase data from the synthetic in-memory evaluation. Keep generated seed files and database snapshots out of source control. The deployment archive now allowlists runtime code, policy, web assets and sample data.
