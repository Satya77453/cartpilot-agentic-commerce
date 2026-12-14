# 🛒 CartPilot — Agentic Commerce Platform

**AI1000 Capstone · IDEA 01 · Agentic Ecommerce Platform · Azure**

**Try the expanded store first** · Run **showcase_windows.bat** or install requirements and run **python -m cartpilot.showcase**. Open http://127.0.0.1:8000 and select Priya. Use Watch agent search in the rotating feature.

**Start here** · [Demo, evidence and limitations](START_HERE.md) · [Eight-slide presentation](docs/CartPilot-Demo.pptx)

The evaluation launcher uses an in-memory synthetic store at http://127.0.0.1:8010. Run `python -m cartpilot.demo` after installation.
The regular app defaults to the expanded showcase catalogue and writes to SQLite. Use **showcase_windows.bat** or **python -m cartpilot.showcase** for the separate offline showcase. Back up existing data before upgrading. Local keys now use a private .seed file beside the database when no signing secret is configured. Keep it private and preserve it across restarts. Sessions reset at restart unless a session secret is set. Existing demo mandates signed using an old default key require fresh consent.

> *Shop in one sentence. Agents do the work. You stay in control — provably.*

CartPilot lets AI agents discover products, compare options, negotiate, manage carts and complete purchases on
behalf of shoppers, **within guardrails the shopper sets and can verify**. An orchestrator coordinates phase agents
(Search, Cart & Negotiation, Checkout, Post-purchase) that act only through **MCP tools** over a **sample product catalogue** and mock inventory, order and payment APIs. In **live mode** you watch the
agent shop on the storefront itself, step by step, and you can speak to it. Every payment requires a **cryptographically signed mandate**:
the AI can prepare a purchase but can never pay on its own.

| Success criterion (catalogue) | Target | Result (deterministic mode, benchmark catalog, effort modelled) |
|---|---|---|
| 10 shopper intents return correct, constraint-compliant products | 10/10 | **10/10** |
| Reduction in shopper effort | ≥ 30% | **54.0% less time · 88.0% fewer interactions** |
| Correct answers on order tracking / replenishment queries | ≥ 90% | **100% (24/24)** |
| Responsible-AI & security tests | — | **17/17** |

See [`reports/EVAL_REPORT.md`](reports/EVAL_REPORT.md). Re-run with Azure OpenAI using `make eval` and put the LLM-mode numbers in your submission.

---

## What makes it different

| # | Feature | Why it matters |
|---|---|---|
| 1 | **Multi-agent orchestration** – Orchestrator plans; Search, Cart & Negotiation, Checkout and Post-purchase agents execute with tool calling | Purposeful agentic AI: reasoning, tools, multi-step workflow |
| 2 | **MCP-native commerce server** – 28 tools + resources + prompts over Streamable HTTP *and* stdio | Any MCP client (VS Code, Claude Desktop, other agents) can shop the store: reusable *agent-ready commerce* IP |
| 3 | **Verifiable consent mandates (AP2-inspired)** – merchant-signed checkout, shopper-signed checkout + payment mandates, open mandates for autonomous refills (Ed25519 JWS) | Proves *who authorised what*; tampering, replay and expired carts are rejected |
| 4 | **Trusted Surface** – approval UI in deterministic code; agents have no payment tool | Prompt injection can never trigger a payment |
| 5 | **Guardian policy engine** (policy-as-code YAML) – per-order & monthly limits, step-up passcode, KYC for age-restricted items, blocked categories, least-privilege tool scopes | Governance & guardrails from the use-case brief |
| 6 | **"LLM proposes, code verifies"** – constraint verifier re-checks every recommendation; grounding check replaces hallucinated prices/order ids | Correct, constraint-compliant results |
| 7 | **Agent-to-agent price negotiation** with a merchant agent bounded by a hidden margin floor | Creative, safe, measurable savings |
| 8 | **Autonomous replenishment** under open mandates + run-out prediction | Human-not-present commerce done safely |
| 9 | **Proactive post-purchase** – delay detection, returns with policy, damaged-item tickets, human escalations | Reduces order-status/tracking effort |
| 10 | **Prompt-injection defences** – local detector + optional Azure AI Content Safety Prompt Shields, spotlighting of tool data, PII redaction before the LLM | Responsible AI |
| 11 | **Tamper-evident audit ledger** (hash chain) + per-answer activity log (every hand-off, tool call and guardrail) | Auditability and explainability |
| 12 | **Live business-value meter** – effort saved per purchase (KLM model); LLM tokens & $ are tracked for the ops console (`/admin`), not shown to shoppers | Storytelling and FinOps |
| 13 | **Agent-ready discovery** – `/.well-known/agent-commerce.json`, schema.org JSON-LD feed, JWKS, OpenAPI | Machine-readable catalog for external agents |
| 14 | **Graceful degradation** – deterministic mode when the LLM is unavailable, over budget, or for zero-cost development | Reliability within a $30 budget |
| 15 | **Shopper-controlled connectors** – the 28 MCP tools are grouped into 7 connectors (Catalog, Cart, Negotiation, Payments, Orders, Subscriptions, Insights) that the shopper can switch off; the tool gateway then refuses those tools and the LLM never sees them | User control and least privilege you can demo |
| 17 | **Product Q&A and review summaries** – "summarize the reviews", "is it worth it?", "compare the top two", "tell me about HDP-101"; a *product in focus* is tracked across turns, and *Ask about this product* attaches the product page to the next question | Answers the questions shoppers actually ask before buying |
| 18 | **Context-aware follow-up suggestions** – chips after every answer and opening suggestions from live state (late orders, items running low, cart), computed in code at no LLM cost; every chip is an action the agents can carry out | Less typing, and the next step is always one click away |
| 19 | **Hybrid routing** – explicit commands (IDs or a clear action: *buy SHO-101*, *track ORD-1003*, *compare the top two*) skip LLM planning; free-form requests use the LLM planner | Reduces planner calls for explicit actions |
| 16 | **Store + assistant UI** – CartPilot's own storefront (indigo/coral brand, line icons, banners, *Deals of the day* countdown, **Offers**, **Mega sale**, **Trending** and **Under ₹999** tabs, department mega-menus and category chips **with product counts**, filters, wishlist, cart with − / + steppers, orders with delivery stepper, Subscribe & Save, address book) plus a full-screen ChatGPT-style assistant (chat history, tool picker, connectors) | Familiar for shoppers without copying any one store; agent features are one click away |
| 20 | **Live agent mode** – switch the assistant to *Live*, give an instruction ("buy wireless earphones under ₹5,000") and watch the agent do it *on the store*: a cursor types the search, opens products, reads reviews, adds to cart and opens checkout, while the panel shows a numbered step timeline with a running clock. Each visual step is driven by a real tool call streamed from the server. Pause, step by step, Normal / Fast / Instant speed, stop, or give a new instruction mid-way; any answer can be replayed with *Watch on store* | Agentic behaviour you can *see* and steer, and the agent still can't pay |
| 21 | **🎙️ Voice** – speech-to-text in the composer and the live panel (English-India or Hindi, Web Speech API in Chrome/Edge), optional spoken replies, **Alt+M** shortcut | Hands-free shopping; accessibility |
| 22 | **Real catalog, up to 100 products per category** – 177 real products with photos and written reviews (DummyJSON) bundled, plus a one-command import of real **Amazon.in** listings into 45 curated categories (smartphones, smartwatches, TVs, ACs, kurtas, sneakers, snacks, yoga mats…) with photos, ₹ prices, ratings and rating counts; 1,465 of them also carry real customer review text. The best-rated, most-reviewed listings are kept, with a per-brand cap so shelves look like a real store | Realistic demo; review answers are grounded in actual reviews |
| 23 | **Address book with re-signed checkout** – add / edit / remove / set default (validated PIN code and mobile); changing the address on the approval sheet re-quotes and re-signs the order, and the first delivery to a new or changed address requires a passcode | Real-world checkout, with a security rule users can see |
| 24 | **Floating assistant on every page** – an animated orb at the bottom-right opens the agent panel (greeting card with cart / orders / offers, a deal picked for you, *What can I help with?* tiles, suggestions, voice input). The store reflows next to it on wide screens, so the agent never hides what it is doing | Shoppers talk to the agent without leaving the page they are on |
| 25 | **Agent studio** (operations console) – operators create specialist agents: name, icon, colour, tagline, instructions, **skills** (least-privilege tool sets), **departments** it may shop in, **maximum order value**, starters, visibility (all or selected shoppers), draft/live. Shoppers switch agents in the assistant. Skills, scope and cap are **enforced in code** (tool gateway, result filter, Guardian) – not just prompted | Multi-agent platform you can extend without code, safely |
| 26 | **Policy studio + simulator** – edit global guardrails (validated and clamped), add custom rules (order value, item price, blocked departments or brands, max quantity, late-night hours, new accounts) with an action (block, human review, passcode, approval) and a scope (tiers or shoppers); dry-run any order through the Guardian and see the full policy trace | Governance an operator can own and test |
| 27 | **Shopper profiles** – *Create your own* on the sign-in page (address, shopping style, monthly budget → guardrails, favourite brands; demo card and UPI), and full profile + guardrail management in the console | Anyone can demo the platform as themselves |
| 28 | **Agentic compare** – tick 2–4 products, *Compare now* opens a spec table with the best value in every row marked, the agent's verdict (best overall / value / rating / delivery, LLM-written when available and grounded on the table) and a follow-up box ("which is better for the gym?") | Decisions, not just tables |
| 29 | **Live sync, every second** – the store and the operations console poll a cheap fingerprint endpoint (`/api/sync`, `/api/admin/sync`) once a second and redraw only what changed: when the agent cancels an order in chat, the *Your orders* page drops the *Cancel* button and highlights the card within a second; cart badge, notifications, refills, addresses and the agent list follow the same way, and console KPIs, recent orders and human-review queues update live | What the agent does and what the page shows never disagree |
| 30 | **Model names and dictation slips** – a model or series the shopper names ("Fire-Boltt **Gladiator**", "Galaxy **S24**", "Rockerz 450") locks search and the agent's picks to that model (the verifier rejects a different model); "A or B" means either. If nothing of that model fits, or the model doesn't exist ("Galaxy S99"), the closest other models are shown and marked *not the model you named*. Common speech-to-text slips are repaired before search ("5 volt" → Fire-Boltt, "one plus" → OnePlus) and shown as *Heard … as …* | Voice shopping that actually finds what was asked for |
| 31 | **Category-aware review summaries** – review themes match the product type (a washing machine is judged on wash quality, spin and installation, not Bluetooth), and the star split always agrees with the average rating | Believable, grounded review answers |
| 32 | **Agent hand-off** – ask a specialist for something outside its departments or skills ("Samsung Galaxy Tab" to *Style Studio*, "find headphones" to *Care Desk*) and it hands the request to the agent that covers it (or CartPilot) instead of answering "I couldn't find anything". The panel switches agent and shows *Style Studio handed this to Gadget Guru* with the reason; the hand-off is traced and audited | Specialists stay narrow and safe, shoppers never hit a dead end |
| 33 | **Search that behaves like a store's** – title matches weighted by how distinctive each word is ("galaxy watch" puts the Galaxy Watch first), accessories never outrank the device ("Cover for Galaxy Tab" ranks below the tab; browsing *Earbuds* shows earbuds before cases and cleaning kits), typo repair ("samsng galxy tab" → *Showing results for samsung galaxy*), and the kind of product is inferred from the words. If a named model has nothing that fits, the agent shows the closest models and says so; if nothing fits at all it shows the **closest options with what each one misses**, instead of asking | Results shoppers expect, and no dead ends |
| 34 | **Conversation memory** – every agent gets the server's conversation state (last search and its requirements, what was shown, product in focus, cart) plus the last ten messages, so follow-ups like "delivery anytime is fine", "cheaper", "other brands" or "under 30k" refine the previous search (in LLM *and* offline mode). The agent asks a question only when a missing detail would change the products completely | Feels like one conversation, not separate prompts |
| 35 | **No double adds** – "buy it" for something already in the cart keeps the quantity ("already in your cart, so I didn't add it again"); only "one more" / "another" / "3 units" changes it. Live mode points at the cart instead of clicking *Add* again | The cart only changes when you mean it |
| 36 | **Vouchers for every product** – department vouchers (TECH10, HOME12, STYLE15, GLOW10, FRESH75, PLAY10) plus store-wide ones; each product page lists the vouchers it qualifies for, the cart and order page let you apply, change or remove one, and the agent applies the best one at checkout (you can take it off) | Real-world savings flow, explained in ₹ |
| 37 | **Negotiate on the order page** – *Negotiate* on the checkout sheet lets your agent haggle with the seller's agent (up to 3 rounds, shown live as a dialogue); the seller re-signs the order at the agreed price, never below its margin floor | Agent-to-agent commerce at the moment it matters |
| 38 | **Pay on Delivery** – cash or UPI at the door for eligible orders (item and seller allow it, total ≤ ₹50,000); product pages say whether it is available and why not, the order page offers it as a payment method, cancellations of COD orders need no refund, and the shopper can ask the agent for "cash on delivery" | Matches how a large share of India pays |
| 39 | **Assistant that sizes itself** – the panel grows with the conversation, widens for tables and carousels, never covers the header or category bar, and tucks into the orb when you go to Account, Orders, Cart or a department; drag the corner to resize (double-click to fit again) or use ⤢ for a large panel. The store reflows next to it | Comfortable on any screen |

## Architecture

```mermaid
flowchart LR
  U[Shopper<br/>web chat] -->|SSE| API[CartPilot API<br/>App Service]
  EXT[External agents<br/>VS Code / Claude / A2A] -->|MCP| MCP[MCP server]
  API --> ORC[🧭 Orchestrator]
  ORC --> SA[🔎 Search] & CA[🛒 Cart & Negotiation] & CO[💳 Checkout] & PP[📦 Post-purchase]
  CA <-->|A2A negotiation| MA[🏪 Merchant agent<br/>margin floor]
  SA & CA & CO & PP --> GW[Tool gateway<br/>least privilege]
  MCP --> GW
  GW --> COM[(Catalog · Inventory · Cart<br/>Orders · Subscriptions · Support)]
  CO --> GU[🛡️ Guardian<br/>policy-as-code]
  TS[Trusted Surface<br/>approval + OTP] -->|signs mandates| PAY[Payment processor<br/>verifies mandate chain]
  PAY --> COM
  ORC -. LLM .-> AOAI[Azure OpenAI<br/>gpt-5.4-mini]
  GW -. scan .-> SH[Prompt Shields]
  API --> AUD[(Hash-chained audit)]
  W[Background agents<br/>replenishment · alerts] --> PAY
```

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · Responsible AI: [docs/RESPONSIBLE_AI.md](docs/RESPONSIBLE_AI.md) ·
Testing: [docs/TESTING.md](docs/TESTING.md) · Demo: [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) ·
Submission guide: [docs/CAPSTONE_SUBMISSION.md](docs/CAPSTONE_SUBMISSION.md)

## Quick start (Ubuntu dev environment)

```bash
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env            # LLM_PROVIDER=offline works with zero cost
make run                        # http://localhost:8000   (ops console: /admin)
python -m cartpilot.data.import_catalog     # optional, one time: real Amazon.in products, up to 100 per category (1-3 min, needs internet)
make test                       # 91 tests, no cloud calls
make eval-offline               # writes reports/EVAL_REPORT.md
```

### Windows (PowerShell)

```powershell
cd C:\cartpilot                       # the folder that contains README.md
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
$env:PYTHONUTF8 = "1"
.venv\Scripts\python.exe -m cartpilot.server
```
Or double-click **run_windows.bat** for the regular store or **demo_windows.bat** for the isolated benchmark.
The Amazon import is optional and requires an approved data source. `make` is not needed: run tests with
`.venv\Scripts\python.exe -m unittest discover -s tests -t .` and the evaluation with
`.venv\Scripts\python.exe -m eval.run_eval --offline`. For VS Code MCP on Windows, change `"python3"` to `"python"` in
`.vscode/mcp.json`.

### Use Azure OpenAI (gpt-5.4-mini)

1. In the lab portal create an **Azure AI Services** resource (S0) in *East US 2* or *Sweden Central*, then deploy
   **gpt-5.4-mini** (Global Standard, small TPM capacity), or run `infra/deploy.sh`, which does both.
2. In `.env` set `LLM_PROVIDER=azure`, `AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com`,
   `AZURE_OPENAI_API_KEY=<key>` and `AZURE_OPENAI_DEPLOYMENT=gpt-5.4-mini`.
3. `make run`. The startup log says which model is in use; tokens and cost per turn are in the ops console (`/admin`). Then `make eval` to record LLM-mode results.

### Deploy to Azure App Service

```bash
az login                                   # the lab subscription (MFA required)
RG=rg-cartpilot LOCATION=eastus2 SKU=B1 ./infra/deploy.sh
```
`infra/main.bicep` creates: Linux App Service plan (F1/B1) + Web App (Python 3.12), Azure AI Services + gpt-5.4-mini
deployment, user-assigned managed identity (Entra auth to Azure OpenAI, no API key in the app), Key Vault (signing seed,
session secret), Log Analytics + Application Insights + diagnostic settings. **After the demo run `./infra/teardown.sh`.**

### Connect any MCP client

* stdio: `.vscode/mcp.json` is included → VS Code lists the *cartpilot* server (28 tools).
* HTTP: `POST https://<app>/mcp` with `Authorization: Bearer <token from /api/login>`.

## Catalog data

| Pack | Used for | Contents |
|---|---|---|
| `showcase` (default) | Expanded demo | 1,792 fictional products plus 177 bundled samples before optional imports. Local AI-generated category illustrations, simulated prices, stock and ratings. |
| `live` (`CATALOG=live`) | The demo store | **DummyJSON** public product catalog, bundled (`cartpilot/data/live/dummyjson_products.json`): 177 products in 29 categories with real brand names, product photos (cdn.dummyjson.com), ratings and written reviews. US prices are converted to ₹ (FX rate for electronics and luxury brands, a purchasing-power factor for everyday goods). **Plus**, after `python -m cartpilot.data.import_catalog`, real **Amazon.in** listings from two public datasets read through the Hugging Face dataset viewer: the *Amazon Sales Dataset* (1,465 listings, Jan 2023: names, ₹ prices and MRP, ratings, rating counts, "About this item" bullets, 8 customer reviews each, photos) and the *Amazon Products Sales Dataset 2023* (552,000 listings in 112 store categories: names, ₹ prices, ratings, rating counts, photos), used to fill each of the 45 curated categories up to 100 products. The best-rated, most-reviewed listings win, at most 12 per brand. Specs such as AMOLED, Bluetooth calling, SpO2, ANC, battery hours, RAM/storage, screen size, AC tonnage and star rating are extracted from the listing text, so constraint search works on real products. |
| `benchmark` (`CATALOG=benchmark`) | Evaluation and unit tests | The original catalog with fictional brands and planted near-miss distractors, so every golden scenario has a known correct answer. `eval/run_eval.py` always uses it. |

Stock levels, delivery promises, rating counts for DummyJSON items, shoppers, orders and payments are simulated. The
datasets are used for education and demonstration only; photos are loaded by the browser from the original CDNs (the
page's Content-Security-Policy allows only those two image hosts). Switching packs or importing new data re-seeds the
local demo database automatically.

## The shopper UI

* **Home**: category strip and rotating banners with product photos, the agent composer (type or 🎙️ speak), live starter prompts, a run-out alert, then *Today's deals*, *Buy it again*, *Picked for you*, your wishlist and *Shop by category*.
* **Product page**: photo gallery, price and MRP, delivery date for your selected address, returns/warranty badges, *About this item*, specifications, **customer reviews** (rating split, themes, review text) and similar products. **Add to cart** turns into a **− 1 in cart +** stepper everywhere the product appears; a "+1" flies to the cart.
* **Assistant orb** (bottom-right of every page): opens the agent panel with a greeting card (cart, orders on the way, offers, a deal for you), *What can I help with?* tiles, suggestions, an **agent picker** (CartPilot or a specialist from the Agent studio) and a **Chat / Live** switch.
* **Live mode** (*Live* in the panel, or *Watch the agent shop for me*): type or speak an instruction; the agent's cursor drives the real pages while the panel shows a numbered step timeline with a clock, and a control bar with Pause, Step by step, speed (Normal / Fast / Instant) and Stop. New instructions are queued. Checkout always ends on the Trusted Surface for you to approve.
* **Offers, Mega sale, Trending, Under ₹999** tabs, a *Deals of the day* countdown and department mega-menus with product counts; category chips show how many products each category has.
* **Compare**: tick *Compare* on 2–4 products; the tray at the bottom shows thumbnails (remove one, or *Clear all*) and *Compare now* opens the agentic compare page.
* **Your account**: orders, **addresses** (add / edit / remove / default, PIN-code autofill for metros), wishlist, Subscribe & Save, spending controls, connectors, payment options. The header *Deliver to* opens an address picker.
* **Search & browse** (header search or category bar): filters for price, rating, brand, stock and delivery, sorting, a compare tray, and a product details panel. *Ask AI* hands the same query to the agent.
* **Shopping assistant**: chat history in the sidebar, a **＋** tool picker, product cards with an *Agent-verified* badge and the checklist behind it, and a collapsible *Worked for…* activity log under every answer.
* **Review your order** (Trusted Surface): price details, delivery address (**Change** re-quotes and re-signs the order), payment method, Guardian checks, cryptographic proof and the passcode step with the reason it is needed. Only this screen can approve a payment.
* **Voice**: 🎙️ in every composer (Chrome/Edge; English-India or Hindi), *🔊 Listen* on every answer and an optional *Voice replies* toggle.
* **Your orders**, **Subscribe & Save**, **Spending controls** and **Connectors & agents** pages. Every action on them is carried out by an agent and logged.
* The previous single-page UI is still available at `/classic`.

## Demo personas (fictional shoppers)

| Persona | City | Shows |
|---|---|---|
| Priya Sharma (Gold) | Bengaluru | constraint search, delayed order (Puma trainers), coffee & tissue refills, injection & overspend guardrails |
| Arjun Mehta (Silver, not KYC-verified) | Mumbai | live mode, negotiation, step-up OTP, cancel ORD-2001 (MagSafe battery), return the Beats Flex earphones, KYC gate |
| Meera Iyer (Silver) | Chennai | budget limits, address change + passcode, microwave & milk refills |
| Ravi (Ops admin) | — | `/admin`: overview, human review, **Agent studio**, **Policy studio + simulator**, **Shoppers & guardrails**, catalog, audit ledger, time-warp |
| *Your own shopper* | any | Sign-in page → **Create your own**: name, mobile, address, shopping style and monthly budget (sets the guardrails) |

## Repository layout

```
cartpilot/
  agents/      orchestrator, phase agents, prompts, runtime (tool loop, tracing, grounding)
  commerce/    catalog (BM25 + constraints), pricing & negotiation, cart/checkout/payments/orders/returns/subscriptions
  trust/       mandates (Ed25519), Guardian policy, verifier, prompt shields, PII redaction, audit ledger, identity/OTP
  tools/       tool registry (OpenAI function schemas) + MCP server
  llm/         Azure OpenAI / OpenAI / OpenRouter client (retries, circuit breaker, budget) + deterministic NLU
  data/        benchmark catalog spec, live catalog (DummyJSON bundle + Amazon.in importers), seed generator
  web/         storefront (index.html, store.js, store.css), assistant panel (pilot.js), live mode + voice (live.js),
               line icons (icons.js), classic UI (/classic), ops console (admin.html/js/css); vanilla JS, strict CSP
  studio.py    shopper sign-up, operator-created agents and policies, policy simulator
  server.py    HTTP API, SSE, MCP endpoint, discovery documents
config/policy.yaml   governance policy-as-code
eval/                golden sets, red-team suite, report generator
tests/               unit/integration tests incl. a fake OpenAI server for the LLM path
infra/               Bicep + deploy/teardown scripts
```

## Cost guardrails ($30 cloud + $5 API)

* Develop in **offline mode** (no LLM spend). Switch to Azure OpenAI for integration, evaluation and the demo.
* gpt-5.4-mini Global Standard ≈ $0.75 / 1M input, $4.50 / 1M output tokens. A typical turn is 3–10k tokens, roughly
  $0.005–0.02. The full evaluation costs well under $1.
* Hard caps: per-session token budget, max 6 agent steps, max 14 tool calls per turn, 30 chat messages/min per user.
* App Service F1 is free; use B1 (~$0.018/hour) only for the demo days, then run `teardown.sh`.
  Log Analytics has a 1 GB/day cap.

## Security notes

* No secrets in code: `.env` locally (git-ignored), Key Vault references + managed identity in Azure.
* All data is synthetic. Do not paste real personal or payment data.
* Demo shortcuts, clearly labelled: persona sign-in (production would use Microsoft Entra External ID) and the
  passcode "SMS" shown in the UI when `DEMO_MODE=true`.
