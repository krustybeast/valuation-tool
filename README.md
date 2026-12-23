# Valuation Tool

A Streamlit app that values a public company the way investment bankers do: an unlevered free cash flow DCF built by revenue segment, with Upside / Base / Downside scenarios, a WACC build, an EV → equity bridge and a WACC × terminal growth sensitivity grid. Apple is pre-loaded from the template; most US-listed companies load live from SEC EDGAR (financials) and Yahoo Finance (price, beta, 10-year Treasury), with default assumptions set from their history. Every assumption is editable and the outputs recalculate on each change.

![The app with the built-in Apple example: sidebar assumptions, headline valuation and the EV → equity bridge](docs/screenshot.png)

**Live demo:** https://ticker-to-dcf.streamlit.app/

## What it looks like

The screenshots show the built-in Apple example with an early-2026 share price ($263.80).

![EV → equity bridge](docs/bridge.png)

*EV → equity bridge: PV of cash flows plus PV of terminal value gives enterprise value, then add cash, subtract debt and divide by shares.*

![Sensitivity grid](docs/sensitivity.png)

*Sensitivity grid: implied share price across WACC and terminal growth, coloured against the current price, with the base case outlined.*

## Run it

Requires Python 3.14.

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

Live tickers need a contact for SEC's API (SEC requires one for automated requests). Create a `.env` file in the project folder (it is gitignored) with one line:

```
SEC_USER_AGENT="<your name> <your email address>"
```

Then choose "Live ticker" in the sidebar, type a ticker and press Load. Banks, insurers and REITs are rejected: an unlevered DCF doesn't fit them.

## Tests

```bash
.venv/bin/pytest          # offline: recorded SEC data and fake Yahoo responses
.venv/bin/pytest --live   # also hits SEC and Yahoo (needs .env)

# Browser test (dev only): drives the app in Chromium, offline on recorded data
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/playwright install chromium   # or skip this if Google Chrome is installed
.venv/bin/pytest --browser
```

The engine tests check every module against the check values in [docs/methodology.md](docs/methodology.md). The app tests (Streamlit `AppTest`, headless) check that the page shows the same values and that each toggle reaches the model.

| Case | Implied price |
|---|---|
| Corrected (WACC 8.7597%) | $211.39 (−19.9% vs $263.80) |
| Mid-year convention | $220.33 |
| Template mode (template's WACC 9.1739%) | $196.82 |

## How it works

The model follows a published Apple DCF template ("(Main) DCF Modeling — Apple example"), documented tab by tab in [docs/methodology.md](docs/methodology.md), with these errors fixed:

- **CAPM:** cost of equity is `Rf + β × ERP`. The template uses `(Rf + ERP) × β`, which overstates WACC by about 0.4pp.
- **Upside:** `implied / current − 1`. The template's formula is reversed and shows +34% where the model implies about −25%.
- **Sensitivity grid:** recalculated live and centred on the base case. The template's grid was pasted as values and had gone stale.
- **Valuation date:** an explicit input with a stub period. There is also a mid-year toggle, and an SBC add-back toggle (adding back SBC is debatable).

The full list is in methodology.md, "Summary: engine deviations from the template".

## Layout

| Path | What it holds |
|---|---|
| `engine/` | Valuation logic only: no UI, no network calls. `model.run_model()` chains revenue → operating → cash flow → WACC → DCF → sensitivity, calling each step once. |
| `app.py` | Streamlit UI. Collects inputs, calls `run_model`, formats the results. No finance maths. |
| `data/apple_example.py` | Apple inputs: the app's defaults and the test fixtures' inputs. |
| `data/edgar.py`, `data/market.py` | SEC EDGAR financials and Yahoo market data, with caching, rate limits and clear failures. |
| `engine/defaults.py`, `data/live_company.py` | Default assumptions from a ticker's history, and the loader that puts it all together (every figure carries its source). |
| `tests/` | pytest suite. `tests/fixtures/apple_template.py` holds the expected values. |

Units are $M for financials, millions for share counts and dollars per share.

## Limitations

- **One revenue segment for live tickers.** Apple is built by segment from the template; any other ticker projects total revenue as a single segment.
- **Default assumptions are mechanical.** Growth, margins, capex and the rest are set from reported history by fixed rules (see methodology.md, "Default assumptions"). They are a starting point to edit, not a forecast.
- **The Apple example uses basic shares.** The template's 14,681m share count is Apple's basic cover-page count, not a diluted one. It is kept so the template's check values hold, and the app labels it "Basic shares". Live tickers use diluted shares.
- **No banks, insurers or REITs.** An unlevered DCF doesn't fit companies whose debt is part of operations, so financial companies (SIC 6000–6799) are rejected.

## Credits

The DCF structure and the Apple example follow an Apple DCF modeling template ("(Main) DCF Modeling — Apple example") from a workshop I attended, used as a reference. The engine reimplements its logic and corrects the errors listed above.

## Possible extensions

Trading comps in the app (`engine/comps.py` is built and tested but not connected to the UI), and a football field chart.
