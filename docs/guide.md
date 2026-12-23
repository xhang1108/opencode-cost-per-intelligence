# Operating guide

## Data flow

CI (`.github/workflows/refresh.yml`, twice daily at 03:23 & 15:23 UTC) runs:

1. `scripts/fetch_aa.py` — Artificial Analysis `cost_per_task` (list price) → `data/aa-models.json`
2. `scripts/fetch_go.py` — Go monthly allowance from the public `opencode.ai/inference/go/v1/models` API (no key); `opencode.ai/console/go.md` supplies row names and a fallback for models the API omits → `data/go-limits.json`
3. `scripts/fetch_console.py` — Console pay-as-you-go prices per model (actual, plus list price and discount label when present) from `opencode.ai/docs/console/models.md` → `data/console-prices.json`
4. `build.py` — merges the three into `data/merged.json`
5. `scripts/save_history.py` — stores a snapshot only when a meaningful fact changes

If Artificial Analysis bumps `intelligence_index_version` while only part of the catalog has scores, `fetch_aa.py` exits 75 without overwriting the previous snapshot; the workflow logs a notice, skips the rest of the refresh, and lets the next scheduled run retry. Same-version coverage drops still fail hard.

`data/merged.json` carries two cost stories:

- `go_effective_cost_per_task` — Go subscription value (`AA cost × $10 / monthly limit`).
- `go_effective_cost_per_task_discounted` — the same value with the discount applied (`× console_discount_ratio`). `console_discount_pct` (e.g. `60`) rounds that ratio for display; `console_discount_source` (`aa`, `page`, or `label`) records where it came from.
- `aa_cost_per_task_used` — Artificial Analysis list price, **never discounted** (Original price).

A 60% lower token price leaves the Go monthly allowance unchanged ($500 GLM-5.3, $100 DeepSeek V4.1 Flash) and makes the same task consume 40% of the allowance, hence the lower effective cost per task. Discount and usage are separate dimensions.

## Console discount parsing

`fetch_console.py` parses every row of the `## Pricing` table: actual input/output/cache prices, plus the optional struck-through list price and `(N% off)` label. The label is recorded but not trusted. It refuses to write only when the table is missing or fewer than 10 rows carry a numeric input price; zero discounted rows is valid. `build.py` strips AA's reasoning-tier parentheses and trailing release digits before exact normalized matching, so `GLM-5.3-Flash` does not inherit `GLM-5.3`'s discount. Discounts are attached **only to `go-standard` rows**; Zen-only models such as Mistral Large 4 are ignored.

The discount is derived from prices, not the label: `pct_page = 1 − actual / list_input` and `pct_aa = 1 − actual / AA list price`. When both exist and agree within 5 percentage points it uses AA (`console_discount_source: aa`), otherwise the page (`page`); the label is the last resort. Discounts below 3% are ignored. `console_discount_ratio` (unrounded) is stored and `go_effective_cost_per_task_discounted = go_effective_cost_per_task × ratio`. A promotion ending needs no expiry field: the actual price returns to the reference price, the price-derived discount falls below the floor, and the badge disappears on the next build. Example: DeepSeek V4.1 Flash list `$0.30 / $1.20 / $0.006` → actual `$0.12 / $0.48 / $0.0024` = 60% off.

## History snapshots

`save_history.py` fingerprints `intelligence_index_version`, Go monthly limits (rows and `aa_missing` share one key per model, so moving between them is not a change), discount percentages (scored rows only; a model in `aa_missing` on either side is skipped, since its discount appearing/vanishing reflects AA coverage, not a Console price change), and AA `cost_per_task` per model. AA cost drift below a 1% median threshold is treated as noise; added/removed AA models always count. When something materially changes, it copies `merged.json` to `data/history/<build_date>.json` and appends an entry to `data/history/index.json` with a human-readable change list. Keying uses `build_date` (detection day), not `snapshot_date` (oldest source fetch). A day with no change gets **no node** — unchanged data is reused from the previous snapshot and "Latest" always reads the live `merged.json`.

Current nodes: 2026-11-21 (Hy4 New limit added), 2026-11-22 (Go discounts added). Older no-change snapshots were dropped; they remain recoverable from git.

The earliest node is the exception: `data/history/2026-11-21.json` (entry date 2026-11-21, build_date 2026-11-22) was seeded by hand from the pre-discount snapshot, so its entry date follows `snapshot_date` rather than `build_date`. Not every node is script-generated, and `save_history.py` will never re-emit that one — that is expected.

## Site controls

- **Go price / Original price** — switches the chart's cost axis. Only Go price can be discounted; Original (AA list) price stays untouched. The `N% off` row badge renders in Go mode only.
- **Free models ($0/task)** — $0 has no position on a log axis, so free rows are drawn in their own FREE column one decade left of the cheapest paid price; a dashed rule marks where the paid scale starts, and a Go free row gets label priority. In the combined view, Original price hides the free row, which would otherwise duplicate the AA list-price row; the Go-only view keeps it.
- **With discount / No discount** — fixed next to the Go price switch in both price modes; it never moves or hides. It is usable only for **Go price + Go/All filter + a snapshot with discounts**. Otherwise it greys out with a reason on hover: `Discount applies to Go price only` (Original price), `AA provider models have no Go discount` (AA filter), or `No discount available for this snapshot` (older snapshot). In the usable state it toggles `go_effective_cost_per_task_discounted` vs `go_effective_cost_per_task`. The `Go $/task` header gains a `(disc.)` suffix only when the current view's rows carry a discount, so the AA filter stays plain even on a discounted snapshot. Disabled, it shows no selected option — thumb hidden, `.on` cleared, `aria-disabled` set — and re-enabling restores the last choice.
- **AA missing** — `merged.json` top-level `aa_missing[]` lists Go models with no AA score (built from the `KNOWN_NO_AA_SCORE` allowlist in `build.py`, each with `aa_status` / `aa_note`). Rendered below the main table as "On Go, awaiting AA score" (model, Go monthly limit, AA status); never enters the chart or main table, since there is no Intelligence Index or cost/task to chart. Older snapshots have no `aa_missing` field, so the section hides. Its limits share the rows key in the `save_history.py` fingerprint, so a rows ↔ aa_missing move alone creates no history node — only a real limit change does. Go tiers in `GO_EXCLUDED` (currently `DeepSeek V4.1 Flash 1214 Fast`, `GLM-5.3 Fast`, `Kimi K3.1 Pro Fast`) are deliberately unlisted everywhere — neither rows nor `aa_missing` — but pass the build guard.
- **Snapshot history** — per-month slider, defaults to the latest month and its latest stop. Within a month it stops only on snapshot days (no-snapshot days are skipped) and tick labels show the day number, aligned under their slider stops; narrow widths stagger them onto two rows instead of dropping any. **Prev/Next** switch months and land on the snapshot nearest the current day-of-month. It updates its label during the drag and lazy-loads `data/history/<date>.json` on release; tick labels are clickable shortcuts. The earliest node carries a `DAY 1` badge. **Back to latest** returns to the latest month and restores the live `merged.json`. Tick tooltips show that day's changes.

## Local verification

```sh
python -m http.server 8899 --bind 127.0.0.1
# open http://127.0.0.1:8899/index.html
node --test scripts/test_history.mjs   # history grouping/alignment/fill regression (10 tests)
python scripts/save_history.py   # expect "no meaningful change" after a rebuild
```
