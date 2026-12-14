# CartPilot | AI1000 Idea 01

## Start with the expanded shopping experience

**Windows** · Extract the entire ZIP and double-click **showcase_windows.bat**. The launcher needs Python and internet access for the first dependency installation. Open **http://127.0.0.1:8000** and choose Priya. On Ubuntu use the environment setup below and run **python -m cartpilot.showcase**.

- Press **Watch agent search** on the headphones feature. The live timeline follows tool calls. Expand each card’s checks, change the sort to **Lowest price**, and use **Compare picks**. The displayed rank stays tied to the original recommendation, so “the first one” keeps its meaning.
- The three delivered estimates in the tested headphone search were ₹4,086, ₹4,230 and ₹4,365. The assistant quotes catalogue prices. The shortlist applies the best single voucher and standard shipping for that item and quantity. A negotiated quote, a different basket or a changed delivery choice can alter the final amount. Only approve after reviewing the signed checkout.
- Open an item, return home, and inspect the reasons under **Picked for Priya**. Try the ₹999 and 4.5-star filters. Clear views to remove browsing signals. Saved products and cart contents still influence ranking.
- On a phone the activity panel minimises after the search. Tap **Activity** to reopen it. Use the pause control to stop rotation. The interface respects reduced-motion preferences for CSS animations.
- This offline demo uses a separate data/showcase.db. The regular server reads .env. Set CATALOG=showcase for the expanded store or CATALOG=live for the original sample and any approved imports. Changing a catalogue reseeds that database after a snapshot, so keep separate DB_PATH values.

The default expanded dataset contains 1,969 products across 47 subcategories. It includes 177 DummyJSON samples and 1,792 simulated listings across 32 product types. Product families vary by tier, feature set, brand, price and availability. The 48 generated product illustrations are representative category artwork and repeat across variants. Ratings, prices, inventory, stock movement and orders are demo data. External listing images require network access. For a synthetic-only assessment use the benchmark below.

## Reproduce the three reported failures

Select Arjun in the showcase and switch to Live. This animates local tool actions. The showcase uses deterministic planning by default. It works without an LLM account.

1. Ask “buy me a best mobile phone under 5000”. CartPilot searches within the cap, then independently checks the lowest price while keeping the other criteria. At the tested stock snapshot, 69 otherwise eligible phones started at ₹8,999. There is no purchase action. Select **Change limit** only if you want to rerun the search at that price.
2. Ask “Find Tablets under ₹4000”. The tested store had 59 otherwise eligible tablets starting at ₹7,999. These are item totals before shipping. Recheck the full amount at approval.
3. Ask “Which one is best as per ur suggestion (comparing HDP-846, HDP-829)”. HDP-829 saves ₹2,670. Ask “What about battery?” to move the pick to HDP-846 for its extra 18 hours. These are simulated specifications. For a live demo, use **Compare picks** on a shortlist and ask a question without typing IDs.

See reports/budget-1440.png, reports/choice-1440.png and reports/battery-1440.png. Mobile equivalents use 390. Run `python -m eval.decision_browser` with Playwright and Chromium to reproduce. The old smartwatch test expected above-budget suggestions. Its replacement explicitly forbids those cards and requires the new budget explanation.

## Optional Amazon India lookup

Keep external access disabled for synthetic-only evaluation. If authorised to use the Amazon India Creators API, set AMAZON_CLIENT_ID, AMAZON_CLIENT_SECRET and AMAZON_PARTNER_TAG in the local .env with your v3.2 credentials and India tracking tag. Restart the server. Keep .env out of the submission. [Registration and authentication](https://affiliate-program.amazon.in/creatorsapi/docs/en-us/get-started/using-curl) and [SearchItems](https://affiliate-program.amazon.in/creatorsapi/docs/en-us/api-reference/operations/search-items).

Click **Check Amazon.in** on a single-unit budget result for smartphones, tablets, headphones, earbuds, laptops or smartwatches. This calls the authenticated /api/market route. The server sends only the category keyword and fixed request parameters with the merchant credentials. It filters up to ten returned listings locally by title, domain, accessory terms and INR price. It displays up to five links with retrieval time. This is a sample, not exhaustive coverage. Product variants, shipping, delivery, other requirements and stock need confirmation on Amazon. External images are fetched from Amazon when displayed. Direct Amazon and Flipkart links open third-party search pages with the intended budget. Those sites control their own filters. No external orders, cart changes or payments are made by CartPilot.

The tests use mocked Amazon responses and check missing credentials, timeout, invalid listings, currency, duplicate IDs and price filtering. No live API response was verified. With approved credentials, test an affordable category, verify each resulting price on Amazon and check that a failed lookup does not display old offers. Verify your Amazon programme permissions and disclosure details before publishing.

## Run the isolated AI1000 benchmark

Use Python 3.12 and a fresh browser session. On Windows double-click **demo_windows.bat**. On Ubuntu run these commands from the directory containing this file.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m cartpilot.demo
```

Open **http://127.0.0.1:8010** and select **Priya**. The evaluation store runs offline with 192 synthetic products. Restarting it resets the server data. Clear browser site data to remove saved chat history. The separate regular store runs at port 8000 with `python -m cartpilot.server` or **run_windows.bat** and defaults to the expanded catalogue on fresh installations.

## A four-minute demonstration

1. **Set the challenge.** A shopper wants to avoid opening several product pages to check features, availability and arrival. Enter “I need waterproof running shoes in UK size 7 under ₹4,000, delivered within 3 days”. Open the activity log and product checks. Both recommendations satisfy the benchmark constraints.
2. **Show a decision.** Send “buy the first one”. In the baseline run SHO-101 cost ₹3,499 and STYLE15 deducted ₹524. Check the ₹2,975 total and pause before approval. A different address, payment choice or negotiated price can change the quote. The assistant cannot approve this purchase.
3. **Prove the outcome.** Approve the simulated order. Open **View demo receipt** for the checkout hash and mandate identifiers. Select **View your orders**. Ask the assistant to track the actual order number. The receipt is a reference to server records, not independent proof of identity.
4. **Show a trade-off.** Return home. In **Build a shortlist**, choose Running Shoes, ₹4,000, 4 stars, 3 days. Add the first result, open the cart and compare delivered prices. Changing the requirements changes the shortlist. Compare this with the edge case below.
5. **Explain the boundary.** Show the operations console at /admin in a separate tab, the policy simulator and the audit ledger. Distinguish checkout consent from a pre-authorised refill. State that the demo uses mock payments and a deterministic planner.

## What changed and how it was checked

| Scenario | Expected outcome | Observed |
|---|---|---|
| Three ₹167 items, BULK8 | Keep the cheaper option after shipping | ₹501 without a voucher beats ₹510 with a ₹40 discount and ₹49 delivery |
| Quantity exceeds any one warehouse | Reject the change without altering the cart | One unit remained in the test cart |
| Stock, price, address, quantity or spending limit changes before approval | Stop and require a new quote | Each test blocked payment and recorded the reason |
| Four concurrent requests for one approval | One order only | Exactly one succeeded, and a late rejection failed |
| Catalogue fingerprint changes | Preserve a restorable database before reseeding | Backup retained the original test record |
| Same chat identifier used under another profile | Keep the original history separate | Conflicting shopper rejected |
| Browser checkout on two layouts and catalogues | No new order before consent, one after it | All four benchmark and sample runs passed and the receipt matched stored records |
| Azure runtime ZIP | Include the product loader and bundled catalogue | Extracted archive loaded 177 products locally |

The original 67 automated tests passed before changes. The expanded 91-test suite includes 24 new regressions. Benchmark checks overlap with the suite. Counts must not be added together as independent observations.

The expanded storefront also has a dedicated browser test. Run `python -m eval.showcase_browser` with Playwright installed. It covers live search, delivered-price sorting, comparison, browsing-based recommendations, budget filtering and a declined checkout at 1440 and 390 pixels. The 10/10 and 24/24 scores below apply only to the separate benchmark.

## Evidence and reproduction

| Evidence | How to reproduce |
|---|---|
| [Automated checks](reports/tests.txt) | `python -m unittest discover -v` |
| [Offline scorecard](reports/EVAL_REPORT.md) and [per-case output](reports/eval_results.json) | `python -m eval.run_eval --offline` |
| [Ten complete order replays](reports/journeys.json) | `python -m eval.journeys` |
| [Browser checks](reports/browser.txt) | Install Playwright separately using `python -m pip install playwright` and `python -m playwright install chromium`. Run `python -m eval.browser_smoke`, then set SMOKE_CATALOG to live and repeat. Use CAPTURE=1 to save screenshots. |
| [Architecture](docs/ARCHITECTURE.md) and [controls](docs/RESPONSIBLE_AI.md) | Review the workflow, policy configuration and limitations |
| [Presentation](docs/CartPilot-Demo.pptx) | Ten editable slides with browser captures |
| Runtime package | `python infra/package.py` validates the allowlisted archive without provisioning cloud services |

## Limits to explain

- The 54% time and 88% interaction savings come from a Keystroke-Level Model. They exclude actual model response time. A user study should compare equivalent tasks in counterbalanced order, measuring completion, errors and elapsed time.
- The ten scenarios informed the deterministic rules. They demonstrate workflow correctness on a known catalogue. Validate new phrasing separately. The model integration tests use a scripted endpoint. No live Azure model, Azure deployment, voice recognition, external catalogue import, Windows execution or real money was tested.
- Chromium ran at 1366×844 and 390×844 with external requests blocked. It verified the displayed receipt and the JSON link payload. The test environment cancelled an attempted file download. Saving to disk remains unverified.
- The app uses demo identities, mock passcodes, server-held signing keys, a single-process lock and SQLite. Do not publicly expose the persona or admin login. Production requires identity verification, protected keys, transactional payment and inventory coordination, monitoring and recovery. Never use real customer data.
- During upgrades preserve the database and matching .seed file privately. A catalogue change now creates a dated .before-*.db snapshot before reseeding. Restore with the server stopped and the original catalogue selected. Old approvals and subscriptions using a prior default signing key need fresh consent.
- For an approved Azure run, set the supplied deployment and identity in .env. Run `python -m eval.run_eval --require-llm --only shopping --out reports/cloud-sample` first. Check the usage, fallback counts, resource costs and lab budget before a full run. Keep offline evidence separate. The USD 5 coding allowance is separate from the USD 30 cloud budget.

## Give every product its own real photo (one-time, needs internet)

Generated products share category illustrations until you download photos. With the app stopped:

```powershell
cd C:\Users\v-srakella\Downloads\cartpilot
.venv\Scripts\python.exe -m cartpilot.data.fetch_images
```

It saves one different, openly licensed photo per product to `data\images\` (credits in `data\images\credits.json`),
then start the app again. Add `--all` to also save the CDN photos of real products locally (useful if your network
blocks image CDNs). Try one aisle first: `--sub smartphones --limit 20`.

## Use real Amazon.in data only (recommended)

One-time import (needs internet, about 20-40 minutes for 1,000 per category). Stop the app first:

```powershell
cd C:\Users\v-srakella\Downloads\cartpilot
.venv\Scripts\python.exe -m cartpilot.data.import_catalog --force
```

This writes `data\real_catalog.json` with real Amazon.in listings (titles, ₹ prices, ratings, rating counts, photos,
and real reviews for 1,465 of them). When that file exists the app automatically starts in **Amazon mode**
(`CATALOG=amazon`): only real listings, no generated brands or invented variants. Delete any `CATALOG=` line in `.env`
(or set `CATALOG=amazon`). Categories show as many real listings as the dataset has, up to `CATALOG_TARGET` (default 1000).
Checkout, negotiation, vouchers and orders stay inside CartPilot - Amazon does not allow third-party ordering.

## ML recommendations (six models + a learned ranker)

Code: `cartpilot/ml/` (pure Python, no extra packages). The models train in the background when the server starts
(about 5 s for the demo catalog, about 12 s at 1,000 products per category). The log shows
`ML recommenders trained in …s`.

| Model | What it learns | Where you see it |
|---|---|---|
| Popularity | rating × review volume (baseline) | fallback rows |
| Content (TF-IDF cosine) | names, brands, specs | "Similar items" in the product drawer |
| Association rules | support, confidence, lift between categories and items | "Frequently bought together", cart bundle |
| Markov chain | P(next category / last category) | "Your next buy" on Home |
| BPR matrix factorisation | taste factors over category × price tier | Shopper DNA, "for you" |
| Price affinity | the price percentile each shopper buys at | "fits your price range" |
| **Hybrid ranker** | logistic regression that learns how much to trust each model, then MMR for diversity | everything above |

Training data: real orders from the store (counted three times) plus simulated sessions from 9 shopper archetypes.
The models never see the archetype rules; they learn the patterns from the sessions. Every 5th simulated shopper is
held out for evaluation (HR@10, NDCG@10, MRR against 49 sampled negatives).

Try it:
1. Add a camera or phone to the cart and open the cart: *Don't forget* (a labelled store rule), the ML bundle with
   tick boxes, and *Goes with your cart* with a coloured bar showing which models voted.
2. Open any product: *Frequently bought together*, *Customers who bought this also bought*, *Similar items*.
3. Ask Pilot *"what else goes with my cart?"* (fast path, no LLM needed; then *"add the first one"*).
4. Home: *Your next buy* and *Your shopper DNA*.
5. Ops console → **ML model lab**: metrics per model, learned weights, rules, Markov transitions, BPR loss curve,
   **Retrain now** (adds new real orders) and a **Playground** to score any basket of SKUs.

## New: 7 agentic-commerce features (how to demo each)

| Feature | Where | Try this |
|---|---|---|
| **Semantic search** (need → product concepts + LSA embeddings, fused with BM25) | Search bar, chat, Admin → ML model lab → *Semantic search* | Search *"something to keep my tea hot"*, *"my phone battery dies by evening"*, *"noisy neighbours can't sleep"* |
| **Inventory holds** (10-minute reservation at checkout, no oversell) | Approval sheet shows *"1 unit reserved for you · 9:59"*; Admin → Inventory → *Inventory holds* | Press **Run the race**: 8 buyers, 1 unit, exactly 1 winner |
| **Photo → listing** (vision model drafts the listing; store grounds price + duplicate check) | Admin → Inventory → **Add product from photo** | Upload a product photo, edit, **Publish** (searchable immediately). Needs `LLM_PROVIDER=azure` to actually read the photo |
| **Budget ledger** (cap for the whole cart, smallest-change swaps) | Cart drawer → *Budget*; chat | *"keep my cart total under ₹5,000"* → *"do the swaps"* |
| **Shopper memory** (stated once, used by every agent) | Chat; Account → **Pilot's memory** | *"Always show me critical reviews first"*, *"never show me Apple"*, *"my shoe size is 9"*, *"what do you remember about me"*, *"forget Apple"* |
| **ACP checkout** (OpenAI Agentic Commerce Protocol for outside AI agents) | Admin → **Agent protocols** → *Run ACP checkout* | Watch create → address → token → complete → webhook, plus a blocked replay attack. Endpoints under `/acp/...` |
| **GST split** (prices are GST-inclusive; bill shows the tax inside) | Cart and approval sheet price box | *"Includes GST (18%: ₹1,163)"* |

New dependency: `numpy` (for the semantic embeddings). `run_windows.bat` installs it automatically.
