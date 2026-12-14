# Valuation Tool

A Streamlit app that values a public company the way investment bankers do: an unlevered free cash flow DCF built by revenue segment, with per-line Upside / Base / Downside scenarios, a WACC build, an EV → equity bridge and a WACC × terminal growth sensitivity grid. Apple is pre-loaded. Every assumption is editable and the outputs recalculate on each change.

Trading comps, live data by ticker and a football field chart are planned (see CLAUDE.md, "Build phases").

## Run it

Requires Python 3.14.

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

## Tests

```bash
.venv/bin/pytest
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
| `tests/` | pytest suite. `tests/fixtures/apple_template.py` holds the expected values. |

Units are $M for financials, millions for share counts and dollars per share.
