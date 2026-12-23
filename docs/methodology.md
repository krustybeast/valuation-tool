# DCF Methodology

Reference model: "(Main) DCF Modeling — Apple example" (Google Sheets, view-only)
This document describes the logic of the reference model so the valuation engine can reproduce it. It records methodology, not the original file.

**Status legend:** ✅ confirmed from formulas · 🟡 inferred from numbers (formula not yet seen, but numbers reconcile) · ⬜ not yet reviewed

---

## General conventions
- **Units:** $M unless stated otherwise
- **Fiscal year:** Apple's FY ends in late September, so "FY25" ≠ calendar 2025
- **Historical period:** FY21–FY25 (5 years)
- **Projection period:** 2026–2035 (**10 years**)
- **Colour convention:** blue = hardcoded input, black = formula. The app should mirror this (editable inputs styled differently from calculated outputs).
- **Scenarios:** every key assumption has Upside / Base / Downside rows plus a "Selected scenario" input (1 = Upside, 2 = Base, 3 = Downside). Scenarios are selected **per line item**, not globally.

---

## 1. Revenue (H) — Historical revenue 🟡

**Purpose:** Historical base for projections and trend reference for setting growth assumptions.

**Inputs (hardcoded, from 10-K):** revenue by segment, FY21–FY25 ($M)
| Segment | FY21 | FY22 | FY23 | FY24 | FY25 |
|---|---|---|---|---|---|
| iPhone | 191,973 | 205,489 | 200,583 | 201,183 | 209,586 |
| Mac | 35,190 | 40,177 | 29,357 | 29,984 | 33,708 |
| iPad | 31,862 | 29,292 | 28,300 | 26,694 | 28,023 |
| Wearables, Home & Access. | 38,367 | 41,241 | 39,845 | 37,005 | 35,686 |
| Services | 68,425 | 78,129 | 85,200 | 96,169 | 109,158 |

**Calculations:**
- `Growth_t = Revenue_t / Revenue_(t−1) − 1` (blank for the first year)
- `Total Net Sales = Σ segment revenue`
- `Total growth_t = Total_t / Total_(t−1) − 1`

**Check values:** Total Net Sales = 365,817 / 394,328 / 383,285 / 391,035 / 416,161. Total growth = — / 7.8% / (2.8%) / 2.0% / 6.4%

**Mapping to the app:**
- The user defines a list of segments (name + historical revenue)
- Default: a single segment = total revenue, auto-filled from EDGAR
- Segment-level history entered manually at first

---

## 2. Revenue (P) — Projected revenue ✅

**Purpose:** Project each segment's revenue for 2026–2035 using the growth rate from that segment's selected scenario.

**Calculations:**
- Selected growth (✅ from formula, e.g. iPhone 2026):
  `=IF(Assumptions!$I10=1, Assumptions!I7, IF(Assumptions!$I10=2, Assumptions!I8, Assumptions!I9))`
  - i.e. 1 → Upside, 2 → Base, **anything else → Downside**
  - The scenario selector is a single cell per segment (absolute column `$I`), applied to every projection year
  - Growth rates are pulled from the **Assumptions** tab
- Revenue (✅ from formula): `Revenue_t = (1 + Growth_t) × Revenue_(t−1)`
- `Revenue_2025` (column H) is a **hardcoded blue input** on this tab (e.g. 209,586), not a link to Revenue (H). It matches Revenue (H) FY25, but it is duplicated.
- `Total Net Sales_t = Σ segment revenue_t`
- `Total growth_t = Total_t / Total_(t−1) − 1`

**Reconciliation (2026, all match the sheet):**
| Segment | FY25 | Scenario | g | 2026 |
|---|---|---|---|---|
| iPhone | 209,586 | 1 Upside | 7.0% | 224,257 |
| Mac | 33,708 | 2 Base | 4.5% | 35,225 |
| iPad | 28,023 | 1 Upside | 6.5% | 29,844 |
| Wearables | 35,686 | 2 Base | 9.0% | 38,898 |
| Services | 109,158 | 1 Upside | 10.5% | 120,620 |
| **Total** | 416,161 | | 7.9% | **448,844** |

**Check values: Total Net Sales 2026–2035**
448,844 / 482,786 / 517,949 / 554,303 / 591,832 / 629,568 / 667,208 / 704,429 / 740,896 / 778,093

**Check values: segment revenue 2035:** iPhone 334,663 · Mac 45,290 · iPad 42,657 · Wearables 78,818 · Services 276,665

**Layout note: duplicated inputs.** The scenario blocks on Revenue (P) (rows 21–49) are **hardcoded copies** (e.g. I22 = `7%` typed in) and are **not used** by any formula. The live inputs are on the Assumptions tab. Editing the blocks on Revenue (P) changes nothing, which is a model-integrity risk worth mentioning in interviews.

**Engine rules derived from this:**
- One source of truth for scenario inputs (the Assumptions equivalent)
- Projection base year links to historical data (no re-typed FY25 values)
- Scenario selector validated to {1, 2, 3}. Don't silently default to Downside like the nested IF does.

---

## 3. Assumptions — Revenue growth scenarios ✅

This is the **live source** for revenue growth inputs (referenced by Revenue (P) formulas). Growth rates by year (2026 → 2035), in %:

| Segment | Case | 26 | 27 | 28 | 29 | 30 | 31 | 32 | 33 | 34 | 35 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| iPhone | Upside | 7.0 | 6.5 | 6.0 | 5.5 | 5.0 | 4.5 | 4.0 | 3.5 | 3.0 | 3.0 |
| | Base | 5.0 | 4.5 | 4.0 | 3.5 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 |
| | Downside | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 |
| | **Selected** | **1** | | | | | | | | | |
| Mac | Upside | 7.0 | 6.5 | 6.0 | 5.5 | 5.0 | 4.5 | 4.0 | 3.5 | 3.0 | 2.5 |
| | Base | 4.5 | 4.0 | 3.5 | 3.0 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 |
| | Downside | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 |
| | **Selected** | **2** | | | | | | | | | |
| iPad | Upside | 6.5 | 6.0 | 5.5 | 5.0 | 4.5 | 4.0 | 3.5 | 3.0 | 2.5 | 2.5 |
| | Base | 4.0 | 3.5 | 3.0 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 |
| | Downside | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 |
| | **Selected** | **1** | | | | | | | | | |
| Wearables | Upside | 10.5 | 10.5 | 10.5 | 10.5 | 10.5 | 10.0 | 9.5 | 9.0 | 8.5 | 8.0 |
| | Base | 9.0 | 9.0 | 9.0 | 9.0 | 9.0 | 8.5 | 8.0 | 7.5 | 7.0 | 6.5 |
| | Downside | 9.0 | 9.0 | 8.5 | 8.0 | 7.5 | 7.0 | 6.5 | 6.0 | 5.5 | 5.0 |
| | **Selected** | **2** | | | | | | | | | |
| Services | Upside | 10.5 | 10.5 | 10.5 | 10.5 | 10.5 | 10.0 | 9.5 | 9.0 | 8.5 | 8.0 |
| | Base | 9.5 | 9.5 | 9.5 | 9.5 | 9.5 | 9.0 | 8.5 | 8.0 | 7.5 | 7.0 |
| | Downside | 9.0 | 9.0 | 9.0 | 9.0 | 9.0 | 8.5 | 8.0 | 7.5 | 7.0 | 6.5 |
| | **Selected** | **1** | | | | | | | | | |

**Observations (worth being able to discuss in interviews):**
- Wearables declined in FY24 (−7.1%) and FY25 (−3.6%), yet even its *downside* case assumes 9% growth in 2026. Downside = Base in 2026–27. This is aggressive.
- The default selection mixes Upside (iPhone, iPad, Services) and Base (Mac, Wearables), so the "default" valuation is not a pure base case.
- All rates step down over time toward ~2.5–3% for hardware, which is sensible since growth should converge toward the terminal growth rate.

---

## 3. Assumptions — Cost assumptions ✅ (inputs, no formulas)

All values are blue hardcoded inputs and **% of total revenue** unless noted.

**Precision (✅ checked by clicking cells):**
- Gross margin: typed exactly as shown (I39 = `47.7%`, J39 = `47.9%`), so the steps are irregular by design
- Operating margin: **pasted values with hidden decimals** (J45 = `33.1657500501694%`, displays 33.2%)
- SG&A % of OpEx: **pasted value with hidden decimals** (I50 = `43.4970711545895%`), not a `1 − R&D` formula, although R&D + SG&A still sum to 100%
- ⇒ The table below is rounded to 1 dp. Using these rounded inputs, the engine will land **close to, but not exactly on,** the template's outputs. See "Testing tolerance" below.

Rates by year (2026 → 2035), in %:

| Line | Case | 26 | 27 | 28 | 29 | 30 | 31 | 32 | 33 | 34 | 35 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Gross margin | Upside | 47.7 | 48.2 | 48.7 | 49.2 | 49.7 | 50.2 | 50.7 | 51.2 | 51.7 | 52.2 |
| | Base | 47.7 | 47.9 | 48.2 | 48.5 | 48.8 | 49.1 | 49.4 | 49.7 | 50.0 | 50.3 |
| | Downside | 47.7 | 47.4 | 47.1 | 46.8 | 46.5 | 46.2 | 45.9 | 45.6 | 45.3 | 45.0 |
| | **Selected** | **2** | | | | | | | | | |
| Operating margin | Upside | 32.9 | 33.3 | 33.7 | 34.1 | 34.5 | 34.9 | 35.3 | 35.7 | 36.1 | 36.5 |
| | Base | 32.9 | 33.2 | 33.5 | 33.7 | 33.9 | 34.1 | 34.2 | 34.2 | 34.2 | 34.2 |
| | Downside | 32.9 | 32.7 | 32.5 | 32.3 | 32.1 | 31.9 | 31.7 | 31.5 | 31.3 | 31.1 |
| | **Selected** | **2** | | | | | | | | | |
| R&D | % of OpEx | 56.5 | 57.4 | 58.3 | 59.2 | 60.1 | 61.0 | 61.9 | 62.8 | 63.7 | 64.5 |
| SG&A | % of OpEx | 43.5 | 42.6 | 41.7 | 40.8 | 39.9 | 39.0 | 38.1 | 37.2 | 36.3 | 35.5 |

**Patterns:** GM Upside +0.5pp/yr, Downside −0.3pp/yr. OM Upside +0.4pp/yr, Downside −0.2pp/yr, Base flattens at 34.2% from 2032. All three cases share the same 2026 starting point. R&D + SG&A = 100% of OpEx.

**Testing tolerance (decided: use the 1-dp inputs above, widen tolerances):** because some template inputs have hidden decimals, test fixtures compare against the template's outputs **within a tolerance**, not to the cent. Measured gaps with 1-dp inputs: gross profit and COGS exact (±$1M); operating income, taxes and NOPAT up to 0.116% → tested at **0.15%**; R&D and SG&A up to 0.32% → tested at **0.35%** (OpEx is a small difference of two large numbers, so OM rounding is amplified). Implied share price within ~1%. To get exact matching later, capture the full-precision values for the *selected* rows only (Base OM I45–R45, R&D I49–R49).

**Likely mechanics (to confirm in 4. Costs):**
- Gross margin and operating margin are each picked by scenario (same nested-IF pattern as revenue)
- `OpEx = Gross profit − Operating income` → OpEx % of revenue = GM − OM
- R&D and SG&A split OpEx using the % rows

---

## 3. Assumptions — Other assumptions 🟡

| Line | 26 | 27 | 28 | 29 | 30 | 31 | 32 | 33 | 34 | 35 | Base? |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Tax rate | 16.0 | 16.0 | 16.0 | 16.0 | 16.0 | 16.5 | 17.0 | 17.5 | 18.0 | 18.5 | of EBIT (TBC) |
| D&A | 2.8 | 2.8 | 2.8 | 2.8 | 2.8 | 2.8 | 2.8 | 2.8 | 2.8 | 2.8 | % of revenue? |
| SBC | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | % of revenue? |
| % change in working capital | 8.0 | 8.0 | 8.0 | 8.0 | 8.0 | 8.0 | 8.0 | 8.0 | 8.0 | 8.0 | **unclear** |
| Capex | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 | % of revenue? |
| Period (PV calc) | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | discount exponent |

**Notes:**
- No scenarios on these lines, just a single case
- Period = 1, 2, 3… (not 0.5, 1.5…) suggests **end-of-year discounting** (to confirm on the DCF tab)
- Tax rate steps up from 2031, plausibly reflecting global minimum tax (15%) pressure and a normalising effective rate

---

## 4. Costs ✅ (key formulas confirmed)

**Purpose:** Build gross profit and operating income from margins, then split operating expenses into R&D and SG&A.

**Historical (2021–2025):** COGS, R&D and SG&A are hardcoded (blue). Gross profit, operating income and margins are calculated.
| | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| COGS | 212,981 | 223,546 | 214,137 | 210,352 | 220,960 |
| Gross profit | 152,836 | 170,782 | 169,148 | 180,683 | 195,201 |
| Gross margin | 41.8% | 43.3% | 44.1% | 46.2% | 46.9% |
| R&D | 21,914 | 26,251 | 29,915 | 31,370 | 34,550 |
| SG&A | 21,973 | 25,094 | 24,932 | 26,097 | 27,601 |
| Operating income | 108,949 | 119,437 | 114,301 | 123,216 | 133,050 |
| Operating margin | 29.8% | 30.3% | 29.8% | 31.5% | 32.0% |

**Projected (2026–2035):**
- `Gross margin_t` = selected scenario from Assumptions ✅ (`=IF(Assumptions!$I41=1, I38, IF($I41=2, I39, I40))`)
- `Gross profit_t = Gross margin_t × Revenue_t` ✅ (`=I22*I17`)
- `COGS_t = Revenue_t − Gross profit_t` 🟡 *(reconciles exactly)*
- `Operating margin_t` = selected scenario from Assumptions ✅ (`=IF(Assumptions!$I47=1, I44, IF($I47=2, I45, I46))`)
- `Operating income_t = Revenue_t × Operating margin_t` ✅ (`=I17*I27`)
- `R&D_t = (Gross profit_t − Operating income_t) × R&D %_t` ✅ (`=(I21-I26)*Assumptions!I49`)
- `SG&A_t = (Gross profit_t − Operating income_t) × SG&A %_t` 🟡 *(mirror of R&D, reconciles)*

**Key insight: OpEx is a plug.** Operating income is driven directly by the operating margin assumption. OpEx = GP − OI is whatever is left over, and the R&D/SG&A split is purely presentational: it doesn't affect operating income or the valuation. (In interviews: "the model drives EBIT margin directly; the expense lines are backed out.")

**Reconciliation (2026):** Revenue 448,844 × 47.7% = GP 214,098 → COGS 234,745. OI 147,785 (implied OM 32.93%, the hidden decimals). OpEx 66,313 × 56.50% = R&D 37,469; × 43.50% = SG&A 28,845. ✓

**Check values (2026 → 2035):**
- Gross profit: 214,098 / 231,254 / 249,651 / 268,837 / 288,814 / 309,118 / 329,601 / 350,101 / 370,448 / 391,381
- COGS: 234,745 / 251,531 / 268,297 / 285,466 / 303,018 / 320,450 / 337,607 / 354,328 / 370,448 / 386,712
- Operating income: 147,785 / 160,120 / 173,312 / 186,883 / 200,801 / 214,562 / 227,978 / 240,845 / 253,313 / 266,031
- R&D: 37,469 / 40,847 / 44,531 / 48,549 / 52,929 / 57,708 / 62,921 / 68,606 / 74,572 / 80,881
- SG&A: 28,845 / 30,288 / 31,808 / 33,405 / 35,083 / 36,847 / 38,701 / 40,650 / 42,563 / 44,469

**Mapping to the app:** the user sets gross margin and operating margin (with scenarios). R&D/SG&A split is optional display only.

---

## 5. NOPAT ✅

**Purpose:** Convert operating income (EBIT) into after-tax operating profit, the starting point for unlevered free cash flow.

**Layout:** rows 20–27 repeat the Costs tab (COGS → operating margin). They are **recalculated on this tab**, not linked: operating income here is `=I17*I27` (local revenue × local margin), the same formula as on Costs. The numbers match, but the logic lives in two places, so a change to the Costs tab wouldn't automatically flow here. The engine should calculate operating income **once** and reuse it.

**Historical (2021–2025):** taxes are hardcoded (blue) from reported tax provision. Tax rate and NOPAT are calculated.
| | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| Taxes | 14,527 | 19,300 | 16,741 | 29,749 | 20,719 |
| Tax rate (= Taxes / OI) | 13.3% | 16.2% | 14.6% | 24.1% | 15.6% |
| NOPAT (`=D26-D29`) ✅ | 94,422 | 100,137 | 97,560 | 93,467 | 112,331 |

*FY24's 24.1% is a one-off: Apple took a ~$10bn charge for the EU state-aid ruling on Irish taxes. It's a good example of why projected tax rates shouldn't simply copy the historical average.*

**Projected (2026–2035):**
- `Tax rate_t = Assumptions!Tax rate_t` ✅ (`='3. Assumptions'!I54`, direct link, no scenarios)
- `Taxes_t = Operating income_t × Tax rate_t` ✅ (`=I26*I30`)
- `NOPAT_t = Operating income_t − Taxes_t` ✅ (`=I26-I29`), equivalently `EBIT × (1 − t)`

The label "Taxes, Excluding Effect of Interest" means these are **unlevered taxes**: tax on EBIT as if the company had no debt. That's correct for an unlevered (FCFF) DCF, since the tax benefit of debt is captured in WACC instead.

**Reconciliation (2026):** OI 147,785 × 16.0% = Taxes 23,646 → NOPAT 124,139 ✓

**Check values (2026 → 2035):**
- Taxes: 23,646 / 25,619 / 27,730 / 29,901 / 32,128 / 35,403 / 38,756 / 42,148 / 45,596 / 49,216
- NOPAT: 124,139 / 134,500 / 145,582 / 156,982 / 168,673 / 179,160 / 189,222 / 198,697 / 207,717 / 216,815

---

## 6. D&A and SBC ✅

**Purpose:** Project the two non-cash charges that sit inside operating income, so they can be added back on the way to free cash flow.

**Historical (2021–2025):** D&A and SBC hardcoded (blue). The % rows are calculated.
| | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| D&A | 11,284 | 11,104 | 11,519 | 11,445 | 11,698 |
| D&A % of net sales | 3.1% | 2.8% | 3.0% | 2.9% | 2.8% |
| SBC | 7,906 | 9,038 | 10,833 | 11,688 | 12,863 |
| SBC % of net sales | 2.2% | 2.3% | 2.8% | 3.0% | 3.1% |

**Projected (2026–2035):**
- `D&A %_t` and `SBC %_t` come from Assumptions (2.8% and 3.0% flat) 🟡 *(presumably direct links like the tax rate; not clicked)*
- `D&A_t = D&A %_t × Revenue_t` ✅ (`=I35*I17`)
- `SBC_t = SBC %_t × Revenue_t` ✅ (`=I38*I17`)
- ⇒ **Both are % of total net sales** (answers the open question)

**Sign convention:** both rows are labelled **"(+)"**, so they are **added back** to NOPAT in the FCF build (to confirm on the FCF tab).

**Interview point: adding back SBC is debated.** SBC is non-cash, but it's a real cost to shareholders: it dilutes them. Adding it back (~$13–23bn/yr here, ~3% of revenue) raises the valuation. Critics (e.g. Damodaran) argue you should either treat SBC as a cash expense, or add it back but use a share count that includes future dilution. Be ready to say which approach the model takes and what the alternative would do to the price.

**Also note:** SBC % has risen every year historically (2.2% → 3.1%) but is held flat at 3.0%, while D&A (2.8%) sits slightly below Capex (3.0%), so net reinvestment is small.

**Reconciliation (2026):** 448,844 × 2.8% = D&A 12,568; × 3.0% = SBC 13,465 ✓

**Check values (2026 → 2035):**
- D&A: 12,568 / 13,518 / 14,503 / 15,520 / 16,571 / 17,628 / 18,682 / 19,724 / 20,745 / 21,787
- SBC: 13,465 / 14,484 / 15,538 / 16,629 / 17,755 / 18,887 / 20,016 / 21,133 / 22,227 / 23,343

---

## 7. Working Capital ✅ (sign convention TBC)

**Purpose:** Estimate how much cash is tied up in (or released from) working capital as revenue changes.

**Historical (2021–2025):** component changes hardcoded (blue) from the **cash flow statement**, using cash flow statement signs: **negative = cash outflow** (WC investment), positive = cash inflow.
| Component | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| Accounts receivable | (10,125) | (1,823) | (1,688) | (3,788) | (6,682) |
| Vendor non-trade receivables | (3,903) | (7,520) | 1,271 | (1,356) | (347) |
| Inventories | (2,642) | 1,484 | (1,618) | (1,046) | 1,400 |
| Other assets | (8,042) | (6,499) | (5,684) | (11,731) | (9,197) |
| Accounts payable | 12,326 | 9,448 | (1,889) | 6,020 | 902 |
| Other liabilities | 7,475 | 6,110 | 3,031 | 15,552 | (11,076) |
| **Change in WC** (sum) 🟡 | **(4,911)** | **1,200** | **(6,577)** | **3,651** | **(25,000)** |
| Change as % of change in net sales 🟡 | — | 4.2% | 59.6% | 47.1% | (99.5%) |

`% = Change in WC_t / (Revenue_t − Revenue_(t−1))` (reconciles for every year)

**Projected (2026–2035):**
- `WC %_t = Assumptions!I57` ✅ (8.0% flat, direct link)
- `Change in WC_t = WC %_t × (Revenue_t − Revenue_(t−1))` 🟡 *(reconciles: 2026 = 8% × (448,844 − 416,161) = 2,615)*
- Only the total is projected. The components are blank in projection years.

**Answers the open question:** the 8% is applied to the **change in revenue**, not the revenue level or the NWC balance.

**⚠️ Sign convention, the key thing to confirm on the FCF tab:**
- Projected values are **positive** (2,615 in 2026).
- In the historical rows' cash flow statement convention, positive = cash **inflow**. So "+8% of revenue growth" would mean growth **releases** cash.
- This is plausible for Apple, which runs negative working capital (it collects from customers before paying suppliers). But it's the opposite of the textbook assumption that growth *consumes* working capital.
- How the FCF tab uses this row decides it: **added** (cash flow statement style) → growth increases FCF; **subtracted** (textbook `− ΔNWC`) → growth reduces FCF. The engine must get this right; it's a classic place for sign bugs.

**Interview point:** historical ratios swing wildly (4% → 60% → 47% → −100%), so the 8% is a judgment call, not a historical average. Be ready to defend it, or say you'd model NWC as days (DSO/DIO/DPO) instead.

**Check values (2026 → 2035):** 2,615 / 2,715 / 2,813 / 2,908 / 3,002 / 3,019 / 3,011 / 2,978 / 2,917 / 2,976

---

## 8. CapEx ✅

**Purpose:** Project capital expenditure, which is subtracted in the FCF build.

**Historical (2021–2025):** capex hardcoded (blue). % calculated as `Capex / Revenue` ✅ (`=D50/D17`).
| | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| Capex | 11,085 | 10,708 | 10,959 | 9,447 | 12,715 |
| Capex % of net sales | 3.0% | 2.7% | 2.9% | 2.4% | 3.1% |

**Projected (2026–2035):**
- `Capex %_t` = Assumptions (3.0% flat) 🟡 *(presumably a direct link)*
- `Capex_t = Capex %_t × Revenue_t` ✅ (`=I51*I17`)
- Labelled **"(−)"**, so subtracted in FCF (shown as a positive number)

**Note:** projected capex (3.0%) is **identical to SBC (3.0%)** every year (13,465 in 2026, etc.). If SBC is added back and capex subtracted, the two cancel exactly. FCF then ≈ NOPAT + D&A ± ΔWC. Worth knowing when you sanity-check the FCF numbers.

**Check values (2026 → 2035):** 13,465 / 14,484 / 15,538 / 16,629 / 17,755 / 18,887 / 20,016 / 21,133 / 22,227 / 23,343

---

## 9. UFCF ✅

**Formula (✅ same for historical and projected):**
```
UFCF = NOPAT + D&A + SBC + Change in WC − Capex
       (=I32 + I34 + I37 + I47 − I50)
```

**Resolves two open questions:**
- **SBC is added back** (treated as non-cash)
- **Change in WC is added**, using cash flow statement signs (positive = cash inflow). So the projected +8% of revenue growth means growth **releases** cash and **increases** FCF.

**⚠️ Engine sign rule:** store the WC line as *cash impact* (positive = inflow) and **add** it. Name it something unambiguous like `cash_from_working_capital`, not `delta_nwc`, because the textbook formula subtracts ΔNWC (positive = investment), which is the opposite sign. Mixing the two conventions is the most likely bug in the whole engine.

**Reconciliation:**
- 2025 (historical): 112,331 + 11,698 + 12,863 + (25,000) − 12,715 = **99,177** ✓
- 2026: 124,139 + 12,568 + 13,465 + 2,615 − 13,465 = **139,322** (sheet: 139,321, rounding) ✓

**Values:**
| | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| UFCF | 97,616 | 110,771 | 102,376 | 110,804 | 99,177 |
| Growth | — | 13.5% | (7.6%) | 8.2% | (10.5%) |

Projected UFCF (2026 → 2035): 139,321 / 150,734 / 162,898 / 175,410 / 188,247 / 199,806 / 210,915 / 221,399 / 231,379 / 241,577
Growth: 40.5% / 8.2% / 8.1% / 7.7% / 7.3% / 6.1% / 5.6% / 5.0% / 4.5% / 4.4%

**⚠️ Interview flag: the 40.5% jump in 2026.** UFCF goes from 99bn to 139bn in one year. About 28bn of the 40bn jump is working capital swinging from a **25bn outflow** in FY25 to a **2.6bn inflow** in 2026. Historically WC has been a net *use* of cash (−31.6bn cumulative over FY21–25), yet the projection assumes it's a source every year. This assumption flatters the valuation and is the first thing a sharp interviewer would challenge. A more conservative choice would be 0% (WC-neutral) or a small negative %.

**Engine options:** `include_sbc_addback` (default True, matching the template) removes the SBC term from UFCF when False. SBC is still projected and displayed. The WC % input may be any finite number, including negative (growth consumes cash, the conservative case above).

**Sanity check:** since Capex = SBC each year, projected UFCF ≈ NOPAT + D&A + ΔWC (e.g. 2026: 124,139 + 12,568 + 2,615 = 139,322).

---

## 10. WACC ✅ (error confirmed)

**Confirmed formula (C16):** `=(C3+C4)*C5*C6 + C9*(1-C10)*C11`
i.e. `WACC = (Rf + ERP) × β × %E + Kd × (1 − t) × %D`. The cost of equity term is **wrong** (see below).

**Exact values checked:** Rf (C3) = **4.25%** (displays 4.3%). All other inputs (β 1.1, ERP 4.2%, %E 97.7%, Kd 4.8%, t 16%, %D 2.3%) are typed in at the displayed precision. Template WACC = **9.1739%** (reconciles with the PV tab's implied 9.1735%). Corrected WACC = **8.7587%** with the template's typed weights, or **8.7597%** with market-value weights (the engine's headline; see "Engine decision" below).

**Inputs (single values, no time series):**
| Input | Value | Source (per sheet) |
|---|---|---|
| Risk-free rate | 4.25% (shown 4.3%) | 10-year US Treasury yield |
| Equity risk premium | 4.2% | Damodaran |
| Levered beta | 1.1 | Yahoo Finance |
| % Equity | 97.7% | $3.88T market cap |
| Pre-tax cost of debt | 4.8% | Apple's outstanding bond coupon rate |
| Tax rate | 16.0% | Historical effective tax rate |
| % Debt | 2.3% | $90.5B total debt → 90.5 / (3,880 + 90.5) = 2.28% ✓ |
| Preferred equity | — | None outstanding |
| **WACC** | **9.2%** | |

**⚠️ Confirmed CAPM error in the template.** The formula multiplies the risk-free rate by beta as well:
- Template: `Cost of Equity = (Rf + ERP) × β`
- Correct CAPM: `Cost of Equity = Rf + β × ERP`

Using Rf = 4.25%:
| | Template | Correct CAPM |
|---|---|---|
| Cost of equity | (4.25% + 4.2%) × 1.1 = **9.30%** | 4.25% + 1.1 × 4.2% = **8.87%** |
| After-tax cost of debt | 4.8% × (1 − 16%) = 4.03% | 4.03% |
| WACC | 9.30% × 97.7% + 4.03% × 2.3% = **9.17%** (shown 9.2%) ✓ | 8.87% × 97.7% + 4.03% × 2.3% = **8.76%** |

The template's WACC is **~0.4pp too high**, which **understates** the valuation. The exact impact on share price will be calculated once the PV/TV tabs are documented. 

**Other interview points:**
- Cost of debt uses the **coupon rate** on existing bonds. Strictly, it should be the current **yield to maturity** (what Apple would pay to borrow today). The effect is tiny here at 2.3% debt weight.
- Weights use **market** equity value and **book** debt, which is standard.
- Beta from Yahoo is a single raw regression beta. Some banks use an adjusted or industry beta instead.

**Engine decision (decided):**
- **Correct CAPM** (`Ke = Rf + β × ERP`), deviation #1. The template's formula is not implemented; "template mode" passes the template's 9.1739% WACC directly to the DCF.
- **Weights from market values**, not typed percentages (deviation #9): `%E = E / (E + D)`, `%D = D / (E + D)`, with E = $3.88T market cap and D = $90,510M total debt (the same debt figure as the Conclusion tab's equity bridge). Weights 97.72% / 2.28% → **corrected WACC = 8.7597%** (headline test value). With the template's rounded 97.7% / 2.3%, the same formula gives **8.7587%** (kept as one test). The 0.001pp gap moves the implied price by only about $0.04 (headline $211.39, see §13).
- The WACC tax rate is its own input (16%), not the projection's year-by-year tax row.
- WACC > terminal growth is validated in the DCF step, which knows g.

---

## 11. PV of UFCF ✅

**Formulas:**
- `Period_t = Assumptions!I59` ✅ (1, 2, … 10)
- `PV_t = UFCF_t / (1 + WACC)^Period_t` ✅ (`=I53/((1+'10. WACC'!$C$16)^I56)`)
- ⇒ **End-of-year discounting confirmed** (no mid-year convention). Single constant WACC for all years.

**Reconciliation (2026):** 139,322 / 1.0917 = 127,614 ✓ (implied WACC 9.17%, matching the WACC tab)

**PV of UFCF (2026 → 2035):** 127,614 / 126,466 / 125,187 / 123,475 / 121,376 / 118,004 / 114,097 / 109,704 / 105,015 / 100,431
**Sum of PV (2026–2035): 1,171,369** (matches the Conclusion tab ✓; the engine on the template's own UFCF gives 1,171,370).

**Interview / design points:**
- **Valuation date.** Period 1 = FY26, discounted a full year, so the model values Apple as of the **end of FY25 (27 Sept 2025)**, consistent with the $3.88T market cap used for WACC weights. If you value today (late 2026), FY26 is already over and you'd need to roll forward or use a stub period.
- **Mid-year convention** (discounting by t − 0.5) is common in banking because cash arrives through the year, not all on 31 Dec. With the Gordon TV also moved to N − 0.5 (see §12), every PV scales by (1 + WACC)^0.5, so value rises by **≈ 4.2%** (engine: $211.39 → **$220.33**).

**Engine timing (deviation #6, decided):**
- Inputs: `last_fiscal_year_end` (Apple: 2025-09-27) and `valuation_date`, which **defaults to the last fiscal year end**, giving stub = 1 and periods 1…10: the template exactly.
- `stub = days(valuation date → FY1 end) / days(last FY end → FY1 end)`, FY1 end = last FY end + 1 year. Valuation date must be in [last FY end, FY1 end).
- Year-1 UFCF is scaled by the stub (the part of FY26 not yet elapsed). Later years are full.
- End-of-year periods: `stub, stub + 1, …, stub + N − 1`. Mid-year: `stub / 2` for year 1, then `stub + t − 1.5` (each year's midpoint).
- Cash and debt are assumed to be as of the valuation date.
- Example: valuing at 15 Feb 2026 (stub 0.614) gives $214.79 (engine, end-of-year).

---

## 12. Terminal Value ✅

**Method: Gordon growth only** (no exit-multiple TV; the exit multiple is shown only as an *implied* sanity check).

**Formulas:**
- Inputs: Year-10 UFCF (241,577), WACC (link to WACC tab, 9.17%), terminal growth **g = 3%** (blue input)
- `TV = UFCF_2035 × (1 + g) / (WACC − g)` ✅ (`=D3*((1+D5)/(D4-D5))`) → **4,030,234**
- `PV of TV = TV / (1 + WACC)^10` ✅ (`=D7/((1+D4)^'11. PV of UFCF'!R56)`) → **1,675,483**
- `EBITDA_2035 = Operating income_2035 + D&A_2035` ✅ (`='11. PV of UFCF'!R26 + R34`) = 266,031 + 21,787 → **287,817**
- `Implied EV/EBITDA multiple = TV / EBITDA_2035` → **14.0x**

**Derived (my calculations):**
- Enterprise value ≈ PV of UFCF 1,171,369 + PV of TV 1,675,483 ≈ **2,846,852** (confirm on Conclusion tab)
- **TV ≈ 59% of EV.** That's normal (typically 50–80%), helped by the long 10-year forecast.

**Interview points:**
- **3% terminal growth** is at the high end. It's roughly long-run nominal GDP, and a common guideline is that g shouldn't exceed long-run GDP growth (2–3%) or the risk-free rate (4.25% here). Defensible, but expect pushback.
- **Implied 14.0x EBITDA** is a good cross-check. Apple trades well above that today (~25x+), so the DCF's terminal assumptions are conservative relative to the market. That partly explains why the DCF price may come in below the share price.
- Banks usually show **both** methods (Gordon and exit multiple). The app should support both and show each one's implied counterpart (implied multiple / implied growth).

**Engine decision: TV discount period under mid-year (decided).** End-of-year: PV of TV discounted from year N (template). **Mid-year on: the Gordon TV is discounted at N − 0.5** (in general, the final year's cash-flow period). Reason: the Gordon formula values a perpetuity of cash flows that also arrive mid-year, so it moves half a year earlier with them. **An exit-multiple TV (not built yet) would stay at N**, because it prices the business at a point in time (year-end), not a stream of cash flows.

**Impact of the CAPM error (EV level, before the equity bridge; engine figures, end-of-year):**
| | Template sheet (9.1739%) | Engine, template mode (9.1739%) | Engine, corrected (8.7597%) |
|---|---|---|---|
| PV of UFCF | 1,171,369 | 1,171,621 | 1,195,466 |
| TV | 4,030,234 | 4,031,313 | 4,321,208 |
| PV of TV | 1,675,483 | 1,675,939 | 1,866,055 |
| **Enterprise value** | **2,846,852** | **2,847,561** | **3,061,522** |
| TV % of EV | 58.9% | 58.9% | 61.0% |
| Implied EV/EBITDA | 14.0x | 14.0x | 15.0x |

The engine-vs-sheet gap in template mode (+0.02% EV) comes only from the 1-dp margin inputs (see §3 "Testing tolerance"). Fed the template's own UFCF, the engine reproduces the sheet within 0.001%.
→ Correcting CAPM raises EV by **$213,961M (+7.5%)** (engine template mode → engine corrected).

---

## 13. Conclusion ✅ (one formula error found)

**Header:** "Value (as of Feb'26)"

| Line | Value | Formula |
|---|---|---|
| PV of cash flows | 1,171,369 | sum of PV of UFCF ✓ |
| PV of terminal value | 1,675,483 | from TV tab ✓ |
| **Total PV (enterprise value)** | **2,846,852** | sum |
| % of EV from TV | 58.9% | |
| (+) Cash & equivalents | 132,420 | input |
| (−) Total debt | (90,510) | input (stored negative) |
| **Value of equity** | **2,888,762** | ✅ `=SUM(D5,D8,D9)` |
| Shares outstanding | 14,681 | ⚠️ labelled "#000's" but actually **millions** (14.68bn shares) |
| **Implied price per share** | **$196.8** | equity / shares 🟡 |
| Current price | $263.8 | input |
| Premium/discount to current | 34.1% | ⚠️ `=D15/D14-1` |

**Equity bridge:** `Equity = EV + Cash − Debt` (no minority interest or preferred, which is fine for Apple).

### ⚠️ Error #2: upside/downside is calculated backwards
- Formula: `Current price / Implied price − 1` = 263.8 / 196.8 − 1 = **+34.1%**
- Correct: `Implied price / Current price − 1` = 196.8 / 263.8 − 1 = **−25.4%**
- The sheet presents a +34% figure when the model actually says Apple is **~25% overvalued**. The number shown is "how much the current price exceeds the DCF value", not "upside to the DCF value".
- **Engine rule:** `upside = implied_price / current_price − 1` (negative = stock looks overvalued).

### Other issues to note
- **Units label:** shares say "#000's" but must be millions for the maths to work. Cosmetic, but sloppy.
- **Valuation date mismatch:** header says Feb '26, but discounting treats FY26 as a full year away (i.e. valuing at end of FY25, Sept 2025). If the date is really Feb '26, about 5 months of FY26 have already passed and cash flows should be discounted by a stub period. The app should take an explicit valuation date and compute discount periods from it.
- **Cash definition (checked against EDGAR):** 132,420 = cash & equivalents 35,934 + current marketable securities 18,763 + **non-current** marketable securities 77,723 at FY25 year end (27 Sep 2025). So it does include the long-term securities. That's defensible (they are liquid Treasuries and corporates, not operating assets), but it adds ~$5/share, so state it. Interview point.
- **Share count (checked against EDGAR):** 14,681m is the **basic** cover-page count from Apple's 10-Q for the quarter ended 27 Dec 2025 (14,681.1m at 16 Jan 2026). A DCF should use **diluted** shares (especially relevant given the SBC add-back). FY25 dilution (diluted − basic weighted average) is 15,004.7 − 14,948.5 = 56.2m, so the approved live-data definition would give ~14,737m.
- **Mixed balance sheet dates:** the debt of 90,510 is also from that Q1 FY26 10-Q: long-term debt 11,827 + 76,685 + commercial paper 1,997 = 90,509 at 27 Dec 2025. Cash, however, is at FY25 year end (132,420; at 27 Dec 2025 it was 144,795). Cash and debt should come from the same balance sheet date. The engine keeps the template's figures for the Apple example so the check values hold; live data reads everything on one date (see "Live data").

### Impact of both corrections (engine figures)
| | Template sheet | Engine, template mode | Engine, corrected |
|---|---|---|---|
| WACC | 9.1739% | 9.1739% | **8.7597%** |
| Enterprise value | 2,846,852 | 2,847,561 | 3,061,522 |
| Equity value | 2,888,762 | 2,889,471 | 3,103,432 |
| **Implied price** | **$196.8** | **$196.82** | **$211.39** |
| vs current $263.8 | sheet shows +34.1% (reversed); correct −25.4% | −25.4% | **−19.9%** |

→ Fixing CAPM adds **+$14.57/share (+7.4%)**. The conclusion is still "overvalued", but by ~20% rather than ~25%.
- **Headline corrected price: $211.39** (full engine chain, 1-dp margin inputs). On the template's own UFCF at the same WACC: $211.34. The 5¢ gap is the hidden-decimal margin inputs.
- Mid-year convention on: **$220.33**.

**Interview story:** "I rebuilt a published Apple DCF and found two errors: a CAPM formula that multiplied the risk-free rate by beta (overstating WACC by 0.4pp and understating value by ~$15/share), and an upside formula calculated backwards, which showed +34% when the model actually implied ~20–25% downside."

---

## 14. Sensitivity ✅ (confirmed stale: pasted values)

**Layout:** implied share price grid
- Rows: **WACC** from 11.0% down to 7.0%, in 0.5% steps (9 rows)
- Columns: **terminal growth** from −0.5% to 4.5%, in 0.5% steps (11 columns)
- The 9.0%/9.5% × 3.0% cells are boxed (bracketing the base case of 9.17% / 3%)

**Selected values ($/share):**
| WACC \ g | −0.5% | 2.0% | 3.0% | 4.5% |
|---|---|---|---|---|
| 11.0% | 127.07 | 142.72 | 151.72 | 170.41 |
| 9.5% | 148.52 | 172.93 | 187.95 | 221.75 |
| 9.0% | 157.24 | 185.92 | 204.09 | 246.49 |
| 8.0% | 177.86 | 218.50 | 246.14 | 317.20 |
| 7.0% | 204.17 | 264.27 | 309.34 | 444.56 |

**⚠️ The table doesn't quite match the live model.** Recalculating with the model's own UFCF, cash, debt and shares:
| WACC / g | Table | Recalculated | Diff |
|---|---|---|---|
| 9.0% / 3.0% | 204.09 | 202.64 | +0.7% |
| 9.5% / 3.0% | 187.95 | 186.61 | +0.7% |
| 11.0% / −0.5% | 127.07 | 126.17 | +0.7% |
| 7.0% / 4.5% | 444.56 | 441.39 | +0.7% |

A constant +0.7% gap across every cell suggests the table was **pasted as values from an earlier version** of the model (e.g. a different share count, ~14,576m vs 14,681m), not calculated live. Google Sheets has no built-in data table, so this is common. **Confirmed:** the cells are typed values, not formulas, so the table no longer reflects the model.

**Engine rule:** the sensitivity grid must be **recalculated live** from the engine (loop over WACC × g), never stored. Its centre cell must equal the headline implied price; add a test for this.

**Engine decision (decided, deviation #5):**
- Each cell is its own `run_dcf` call with the base assumptions, changing only WACC and g. Everything else is held fixed: UFCF, terminal EBIT/D&A, valuation date/stub, mid-year toggle and the equity bridge. The module does no valuation maths of its own.
- **Axes are centred on the base case** (`base + k × step`, k = −4…+4), not the template's absolute 7–11% / −0.5–4.5% axes. The template's grid can't contain the corrected base WACC (8.7597%) and would drift off-centre as WACC inputs change. Bankers centre the table so the middle cell ties to the headline. Because k = 0 gives exactly the base value, the centre cell matches the headline price **exactly**, not just within rounding.
- **Defaults: 9 × 9.** WACC in **0.5%** steps (6.76%–10.76% for Apple). Terminal growth in **0.25%** steps (2.0%–4.0%). g is finer than the template's 0.5% because price is more sensitive to g near the base, and the range stays under the 4.25% risk-free rate. Both steps (and the number of steps each side) are parameters, so the UI can change them. Explicit axes can also be passed, for example the template's axes, as used in the test below.
- Cells where the DCF is undefined (WACC ≤ g) are left empty (`None`) instead of raising an error, so one bad corner doesn't break the table. The base case itself must still be valid.
- Each cell also stores its upside against the current price, taken from `run_dcf`, for colour-coding in the UI.

**Check values (engine):**
- On the template's axes with the template's own UFCF, the engine reproduces the "Recalculated" column above (202.64 / 186.61 / 126.17 / 441.39).
- Corrected grid (full chain, 8.7597%, end-of-year, $/share):

| WACC \ g | 2.00% | 2.50% | 3.00% | 3.50% | 4.00% |
|---|---|---|---|---|---|
| 6.76% | 276.24 | 298.77 | 327.29 | 364.56 | 415.34 |
| 7.76% | 226.47 | 240.33 | 257.11 | 277.82 | 304.05 |
| **8.76%** | 191.54 | 200.67 | **211.39** | 224.15 | 239.59 |
| 9.76% | 165.70 | 172.02 | 179.27 | 187.69 | 197.56 |
| 10.76% | 145.84 | 150.38 | 155.50 | 161.32 | 168.00 |

  (Every other row and column of the 9 × 9 grid is omitted here.) Getting past the current $263.8 needs the top-right corner: every g at 6.76% WACC, g ≥ 2.5% at 7.26%, g ≥ 3.25% at 7.76%, or g = 4.0% at 8.26%. At the base WACC, no g up to 4.0% gets there.

**Interview points:**
- Range is huge: $127 to $445 per share. That shows how much a DCF depends on two assumptions.
- Even the most generous common case (7% WACC, 3% g → $309) is needed just to justify the current $263.8. The market is pricing in lower risk or higher long-run growth than this model.

---

## Engine wiring (`engine/model.py`) ✅

No new calculations. `run_model` calls each step once, in model order (revenue → operating → cash flow → WACC → DCF → sensitivity), so the chain lives in one place (deviation #4). Three wiring rules:
- **Template mode:** an optional WACC override replaces the computed WACC in the DCF and sensitivity grid; the correct-CAPM build is still calculated and shown (§10).
- **One debt figure** feeds both the WACC weight and the equity bridge (both $90,510M for Apple, §10, §13); inputs where they differ are rejected.
- **Year-1 UFCF growth** is measured against the last historical UFCF (FY25 99,177), with the SBC toggle applied to both. Engine: +40.38% vs the template's 40.5% (1-dp margin inputs, §3).

---

## Live data (Phase 3)

Any US ticker loads from SEC EDGAR (`data/edgar.py`; market data and default assumptions follow in later steps). The template's figures stay the Apple example; live data follows the rules below. Code and tests: `data/edgar.py`, `tests/test_edgar.py` (recorded SEC JSON in `tests/fixtures/edgar/`).

### Source
- SEC's **companyfacts** API (XBRL from 10-K/10-Q filings). It holds only standard us-gaap/dei tags: company-specific lines and **segment data are not available**, so live tickers have one revenue segment (total revenue).
- Requests carry a User-Agent with a name and contact email (SEC requirement), read from `SEC_USER_AGENT` in the gitignored `.env`. Throttled to 5 requests/second (SEC's limit is 10), retried with backoff, cached on disk for a day.
- **Financial companies are rejected** (SIC 6000–6799: banks, insurers, brokers, REITs). Their debt is operating, not financing, so unlevered FCF isn't meaningful; they are valued on equity cash flows or P/B, P/E.

### Historical years (income statement and cash flow)
- The last **5 consecutive fiscal years** from 10-Ks; at least 3 are needed.
- **Year labels are the company's own:** the `fy` of the 10-K that first reported the year (that 10-K is the year's own annual report). No date rule fits every company: Johnson & Johnson's FY2022 ended on 1 Jan 2023 (a 52/53-week year), Home Depot calls the year ending 2 Feb 2025 fiscal 2024, Walmart calls the year ending 31 Jan 2025 fiscal 2025. Labels are used only if each is the end year or the year before and they run consecutively; otherwise they count back from the last year's end year (the year before if it ends in the first week of January), so labels are always unique and consecutive. Checked on JNJ (2021–2025, previously 2022, 2023, 2023, 2024, 2025), HD, LOW, TGT, WMT, NVDA, COST, PEP, INTC, DIS, DE, MDT, NKE, AAPL, MSFT, KO, PG.
- A fact counts as annual if it covers **350–380 days** (52/53-week years). This drops the quarterly figures 10-Ks also contain.
- Facts are keyed by **period end date**, never by XBRL's `fy` field: `fy` is the year of the *filing*, so a 10-K's prior-year comparatives carry the new year (`fy` is used only for year labels, below).
- Several tags per line, tried in priority order **year by year** (companies switch tags, e.g. `Revenues` → `RevenueFromContractWithCustomer…` after ASC 606). When a year is reported in several 10-Ks, the **latest-filed** value wins (restated, comparable with recent years).
- Revenue is required. COGS, R&D, taxes, D&A, SBC and capex become 0 with a warning when missing. R&D tries `ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost` first: a company tagging both uses the plain tag for acquired in-process R&D (JNJ: 0 / 0 / 483 / 1,841 / 109 against R&D of 14,000–17,000).
- **Operating income** is `OperatingIncomeLoss` when it is reported for every year. Otherwise (Nike, J&J, Merck, Pfizer, Lilly, BMY and IBM don't tag it; Deere and Honeywell miss some years) **every year is derived the same way**, never a mix of reported and derived years, so margins stay comparable. The row is labelled derived in the sources, with a warning that shows the arithmetic and, where some years were reported, derived vs reported:
  1. **Pre-tax income − non-operating lines** (`IncomeLossFromContinuingOperationsBeforeIncomeTaxes…`). Which lines, and with which sign, comes from the **income statement calculation in the latest 10-K's XBRL calculation linkbase** (`…_cal.xml`, fetched only when needed). companyfacts can't say whether one line includes another, and filers differ: Merck, Pfizer and BMY put interest *inside* "other (income) expense, net", Lilly puts it inside a non-operating total, J&J shows interest income, interest expense and other (income) expense as separate lines. The linkbase tree is walked from pre-tax income, multiplying weights; a non-operating line (interest expense, interest income, net interest, other non-operating income (expense), a non-operating total) is removed once with its overall sign and not walked into, so nothing is counted twice. Company-specific lines (not in companyfacts) stay in EBIT and are listed. Values for every year come from each line's tags, year by year.
     Without the linkbase: pre-tax income + interest expense − interest income − other non-operating income, each where tagged (− net interest income where no gross interest expense is tagged), with a warning that interest may be counted twice.
  2. **Gross profit (or revenue − COGS) − SG&A − R&D**, when pre-tax income and interest lines aren't available. Other operating lines (restructuring, amortisation, impairments) are left out, so the warning says EBIT may be overstated.
  If neither covers every year, the ticker is refused with the reason.
  **Check** (latest year, bottom-up from the same calculation tree: revenue − each operating line): Nike FY2026 3,900 − 50 − 53 = 3,797 (= gross profit 19,911 − SG&A 16,114); Merck FY2025 21,067 + 151 = 21,218; Lilly FY2025 25,731 + 571 = 26,302; Honeywell FY2025 5,476 − 1,247 + 1,344 = 5,573, all tying exactly. J&J FY2025 32,581 − 1,056 + 971 − 7,209 = 25,287; bottom-up gives 25,368 before its company-specific in-process R&D impairment line (81). Merck shows why the linkbase matters: adding interest back as well would give 22,232, overstating EBIT by 1,014.
- **D&A fallback:** if no cash-flow D&A tag is used (Microsoft and Alphabet tag theirs with custom tags), D&A = depreciation + intangibles amortisation from the notes, with a warning: note figures are often rounded (Microsoft's to $100M) and may leave out other amortisation.
- **SG&A is a plug:** SG&A (& other) = revenue − COGS − R&D − operating income, so historical EBIT ties exactly to reported operating income. It's compared with reported SG&A (the SG&A tag, else selling & marketing + G&A); if they differ by more than $1M in any year, the row is labelled "SG&A & other" (e.g. Coca-Cola's "other operating charges").
- **Working capital:** the standard change-in-WC lines from the cash flow statement, converted to **cash impact** (XBRL `IncreaseDecrease…` facts are positive when the balance rises, so asset lines flip sign). Each year's components all come from **one filing**: the latest 10-K reporting that year. Companies regroup WC lines and restate prior years on the new grouping, so mixing filings double counts (Apple's deferred revenue was a separate line through FY22, then folded into other liabilities: mixing gave FY22 1,678 instead of 1,200). A combined line (e.g. "accounts payable & accrued liabilities") is dropped when its parts are reported. Only standard tags exist, so a company's WC total can differ from its 10-K.
- **Check:** Apple FY21–FY25 from EDGAR matches Revenue (H), Costs, D&A, SBC, capex and every WC component in this document exactly (WC totals (4,911) / 1,200 / (6,577) / 3,651 / (25,000)).

### Balance sheet (approved definitions; every component shown separately)
- One date: the **latest 10-K or 10-Q** balance sheet (the latest date with cash reported). Cash and debt are read on the same date. If a balance is repeated in later filings, the **earliest-filed** value wins: later filings repeat old balances rounded (Apple's FY25 long-term debt is 90,678 in the 10-K, 90,700 in the next 10-Q).
- **Cash** = cash & equivalents + current marketable securities + short-term investments + non-current marketable securities. Long-term *investments* (mostly equity stakes) are not counted.
  - Marketable securities tags include `DebtSecuritiesCurrent` / `DebtSecuritiesNoncurrent` (NVIDIA's balance sheet line since late 2025: 24,423 at 25 Oct 2026, previously missing).
  - `DebtSecuritiesCurrent` and `AvailableForSaleSecuritiesDebtSecuritiesCurrent` are used only when short-term investments aren't reported on the date: some filers use them in a note breaking down short-term investments (Pfizer: short-term investments 12,448 = AFS debt 9,118 + held-to-maturity 1,680 + equity securities 1,650, previously counted twice).
  - **Total AFS debt securities** (`AvailableForSaleSecuritiesDebtSecurities`, a note figure) can include securities already in cash equivalents. It is used only when no securities line is reported and cash equivalents are reported as 0; otherwise it is left out with a warning giving the amount.
- **Cash & equivalents** uses `CashAndCashEquivalentsAtCarryingValue`, then `Cash`, then, as a last resort, the cash flow statement total that adds restricted cash (`CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents`, labelled in the sources). P&G, Chevron and Starbucks tag only that total on recent balance sheets; since the balance sheet date is the latest date with cash, theirs had been stuck in 2019, 2024 and 2022.
- **Debt** = long-term debt (current + non-current) + commercial paper + other short-term borrowings. Operating leases are excluded (EBIT already bears the lease cost); finance leases are included only where a company tags them together with debt. If the current/non-current split isn't reported, total long-term debt is used. If neither commercial paper nor short-term borrowings is reported, a "loans & notes payable" total (which includes commercial paper) is used instead, so commercial paper is never counted twice. The long-term total falls back to `LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities` (Chevron: 32,803, incl. finance leases). If current long-term debt, commercial paper and short-term borrowings are all unreported (and no total replaced one of them), "debt due within one year" (`DebtCurrent`, which covers all three) is used: P&G 17,028, Merck 4,088 at 30 Sep 2026.
- **Stale dates are warned:** a balance sheet dated before the last fiscal year end (cash tagged in a way that isn't read), or an annual history ending more than 400 days before the balance sheet (the latest 10-K's revenue tagged in a way that isn't read). Every other figure is read on an exact date: the balance sheet components on the balance sheet date, weighted shares and interest at the fiscal year end, year-end debt on the 10-K balance sheets.
- **Cost-of-debt inputs:** interest expense for the latest fiscal year (`InterestExpenseNonoperating`, then `InterestExpense`, `InterestExpenseDebt`) and total debt (definition above) on the balance sheets at the last two fiscal year ends, so the average matches the year the interest is for. Apple hasn't tagged interest expense since FY23, so its default falls back (see "Default assumptions").
- **Diluted shares** = latest cover-page share count (all classes in that filing summed) + dilution from the latest fiscal year (diluted − basic weighted average, floored at 0). If no cover-page count is available (common with several share classes, e.g. Alphabet), or the latest is **dated before the last fiscal year end**, the diluted weighted average is used, with a warning. Some companies stopped tagging a total: Nike's latest is 855.4m on 17 Jul 2015, before its 2015 2-for-1 split, against a FY2026 diluted weighted average of 1,481.0m (also UPS 2010, Ford 2011).
- If the cover count differs from the last fiscal year's **basic** weighted average (like for like) by more than **20%**, the cover count is kept but warned: a split, spin-off, large buyback or issuance, or a tagging error (Honeywell: 317.4m vs 639.0m; McDonald's tags its weighted averages in millions as if they were shares).


### Market data (`data/market.py`, Yahoo Finance via yfinance)
yfinance is unofficial and unreliable, so every field carries its source and, when missing or replaced, a warning. Nothing fails the page. Each Yahoo call has a 10-second timeout; complete results are cached for 15 minutes (results with any warning are not cached, so they are retried).
- **Current price:** Yahoo's last price, in USD. **No fallback:** if it's missing, the field stays empty and must be typed in (a made-up price would silently set the upside).
- **Beta:** Yahoo's raw 5-year monthly beta vs the S&P 500 (not Bloomberg's adjusted beta), kept if 0 < β ≤ 5. A β ≤ 0 would put the cost of equity at or below Rf.
  - **Calculated beta when Yahoo's is missing or outside (0, 5].** Yahoo's profile often has no beta on cloud hosts (the hosted app fell back to 1.0 for every ticker), so the same statistic is calculated from Yahoo's monthly price history:
    - **Prices:** month-end `Close`, adjusted for splits but **not dividends** (price returns), for the stock and for `^GSPC`, the S&P 500 price index. Mixing a dividend-adjusted stock with a price index would tilt the comparison.
    - **Returns:** simple returns `r_t = P_t / P_(t−1) − 1` between **consecutive calendar months**, only months both series have. The current month is unfinished and is dropped. A missing month drops the returns on both sides of it instead of creating a two-month return.
    - **Window:** the last **60** monthly returns (5 years, Yahoo's window). At least **36** are needed; with fewer, β = 1.0 with a warning.
    - **Beta:** the OLS slope, `β = cov(r_stock, r_index) / var(r_index)`.
    - It must also be in (0, 5]; otherwise β = 1.0 with a warning. The source line says "Calculated", why Yahoo's beta wasn't used, and how many months went in.
    - **Check values (2026-12-23, Nov 2021 – Nov 2026, 60 returns):** MSFT 1.057 calculated vs Yahoo 1.057; KO 0.263 vs 0.262; AAPL 1.071 vs 1.071. The match suggests Yahoo uses the same method.
  - **Fallback:** if neither beta is usable (or the price history can't be fetched), **β = 1.0** (the market's beta) with a warning.
  - The result, Yahoo's or calculated, is the **raw beta**: the Blume adjustment below applies to either.
- **Risk-free rate:** the 10-year US Treasury yield (`^TNX`, quoted in percent, ÷ 100). Kept if in (0%, 15%]; otherwise **4.25%** (the Apple template's Rf) with a warning.
- **Shares and market cap from Yahoo are reference only.** The bridge uses EDGAR's diluted shares, and the WACC's equity value will be price × those same shares (step 4), so the WACC weights and the implied price use one share count. Yahoo's share count is the same cover-page figure as EDGAR's (Apple 14,532.2m), a useful cross-check.


### Default assumptions (`engine/defaults.py`)
Live tickers start from rules applied to their reported history; every default stays editable and the app shows its source. The Apple example keeps the template's own assumptions (including its β of 1.1 and g of 3%).

| Line | Default | Why |
|---|---|---|
| Revenue | One segment, "Total revenue" | EDGAR has no segment data |
| Revenue growth | Base starts at the historical CAGR (5 years of data = 4 years of growth) and fades linearly to terminal growth in year 10. Upside / downside = base ± 2pp in year 1, converging to base by year 10. A CAGR outside [−10%, 25%] is clamped, with a warning | Growth must have converged when the Gordon formula takes over. CAGR is less distorted by one bad year than an average of yearly rates |
| Gross margin, operating margin | Base = 3-year average, flat. Cases equal in year 1, then upside / downside drift ±0.25pp a year (the template's shape). Operating margin is kept ≤ gross margin in every case | Recent years are the best guide to the run-rate |
| Tax rate | **Median** effective rate (taxes ÷ EBIT) over years with EBIT > 0, clamped to [10%, 30%]; 21% statutory if EBIT ≤ 0 in every year. The same rate is used in the WACC | The median ignores one-offs (Apple FY24's 24.1%) |
| R&D % of OpEx | Last year's share | Display split only |
| D&A, SBC | 3-year average % of revenue, flat | Same approach as the template |
| Capex | Starts at the 3-year average % of revenue and **fades linearly to D&A %** by year 10 (up or down) | The terminal year is grown forever, so it must be a steady state: capex ≈ D&A, the asset base just maintained. Holding an investment peak flat understates value (Microsoft: 25.3% capex vs 10.0% D&A, implied $292 flat vs $426 faded). Deviates from the template's flat capex, which this rule doesn't apply to (Apple example keeps 3.0% flat) |
| Working capital | **0%** of the change in revenue; the window's aggregate ratio is shown beside it | Ratios swing wildly (Apple: 4% → 60% → 47% → −100%), so an average is noise |
| Beta | **Blume-adjusted:** 0.67 × raw beta + 0.33 (raw = Yahoo's, or calculated when Yahoo has none; see "Market data"), with the raw beta and its source shown next to it | Betas regress toward 1 over time; this is Bloomberg's "adjusted beta", the banker standard. Coca-Cola's raw 0.26 becomes 0.51 |
| Risk-free rate | 10-year Treasury yield (`^TNX`) | See "Market data" |
| Equity risk premium | 4.2% (Damodaran, as in the template) | Not pullable; update yearly |
| Pre-tax cost of debt | Interest expense ÷ average debt (last two fiscal year ends), kept if within Rf + [0%, 6%]; otherwise Rf + 1.5%, with a warning | No free source of bond yields. Outside the band the ratio reflects old coupons or capitalised interest, not today's cost of borrowing |
| Market cap (WACC equity value) | Price × the bridge's diluted shares | The WACC weights and the implied price use one share count |
| Debt, cash, shares | The balance sheet and share count above; one debt figure for the WACC and the bridge | §10, §13 |
| Terminal growth | 2.5% | Below Rf, inside long-run nominal GDP growth |
| Valuation date | **Today** (Apple example: FY25 year end), kept inside [last FY end, FY1 end). If today is past FY1 end (that 10-K isn't in EDGAR yet), the day before FY1 end, with a warning | Today's price and market cap pair with today's date; the stub period handles the part-year (deviation #6) |

A current price is required to build the defaults (the bridge and the WACC's equity value need it): if Yahoo has none, the app asks for it.

---

## Trading comps (Phase 4)

The template has no comps tab, so these rules are the engine's own (approved). Code and tests: `engine/comps.py`, `tests/test_comps.py` (a hand-calculated synthetic peer set; check values in the test docstring).

**Principle: every peer is built like the target.** Peer financials come from EDGAR with the same definitions as the DCF (cash, debt, diluted shares, EBITDA); only the price comes from Yahoo. Yahoo's own multiples use different EV and EBITDA definitions, so they're shown only as a cross-check (and as a labelled fallback for foreign peers, below). Multiples are only comparable when the numerator and denominator are defined identically for every company.

### Definitions
| Item | Definition | Why |
|---|---|---|
| Market cap | Price × diluted shares (cover page + FY dilution, as in "Live data") | One share count across the DCF, EV and P/E |
| EV | Market cap + debt − cash (the bridge's cash and debt) | The DCF bridge run backwards, so the target's implied price undoes exactly what built the peer's EV. A peer identical to the target values it at its own price (tested) |
| LTM | Latest 10-K: the fiscal year. Latest 10-Q: last FY + current year-to-date − prior year-to-date, both year-to-date figures from the **same 10-Q** (details below) | Standard LTM build. LTM also lines up peers whose fiscal years end in different months |
| EV/Revenue | EV ÷ LTM revenue | |
| EV/EBITDA | EV ÷ LTM EBITDA, EBITDA = operating income + D&A as reported | Same EBITDA as the DCF's implied exit multiple (§12) |
| P/E | Market cap ÷ LTM net income attributable to the parent | Same as price ÷ EPS on one share count. Quarterly EPS doesn't add up exactly to a year, because the share count changes |

### LTM build (`data/edgar.py`, `ltm_figures`)
- **Which filing:** the latest 10-Q whose period ends after the last fiscal year end in the 10-Ks; if there is none, the latest filing is the 10-K and LTM = that fiscal year. The FY figure uses the annual rules in "Live data" (latest-filed value).
- **Year-to-date periods are matched by start date**, the day after the fiscal year end (±3 days for 52/53-week calendars), not by length. This separates them from the 3-month figures in the same 10-Q, and copes with quarters that end on a weekday: Coca-Cola's year-to-date periods are 274 days (to 2 Oct 2026) and 268 days (to 26 Sep 2025).
- **Both year-to-date figures come from the one 10-Q.** Its prior-year comparative is restated on the current basis, as with working capital in "Live data".
- **Lines:** revenue, operating income and **net income (`NetIncomeLoss`, which is attributable to the parent by definition)**. Each line tries the fiscal year's own tag first, then the line's other tags. The current and prior year-to-date figures must use the same tag.
- **D&A uses the fiscal year's own definition only:** the cash-flow D&A tag, or depreciation + amortisation from the notes when that's what the annual history used (Microsoft). If the 10-Q doesn't report it, LTM D&A = last FY D&A, with a warning (so LTM EBITDA = LTM EBIT + last FY D&A).
- **No LTM** (no net income tag, no prior-year comparative, or only one fiscal year on record, e.g. a recent IPO): the reason is a warning and the DCF still loads; that company can't be a comp.
- **Minority interest** (`MinorityInterest`) is read on the balance sheet date for the warning in "Data that can't be pulled reliably". It is not added to EV.
- **Check values** ($M, `tests/test_edgar.py`):

| Company | Basis | Revenue | EBIT | D&A | EBITDA | Net income |
|---|---|---|---|---|---|---|
| Apple | FY2026 (10-K) | 478,834 | 158,063 | 13,423 | 171,486 | 132,175 |
| Apple, as of Q3 FY26 10-Q | FY25 + YTD to 27 Jun 2026 − YTD to 28 Jun 2025 | 466,823 | 154,859 | 13,100 | 167,959 | 128,930 |
| Microsoft | FY26 + YTD to 30 Sep 2026 − YTD to 30 Sep 2025 | 346,445 | 163,191 | 42,500 | 205,691 | 142,631 |
| Coca-Cola | FY25 + YTD to 2 Oct 2026 − YTD to 26 Sep 2025 | 51,054 | 15,337 | 1,019 | 16,356 | 14,629 |

### NM ("not meaningful")
A multiple is NM, and is shown but **left out of the statistics**, if:
- its denominator is ≤ 0 (revenue, EBITDA or net income), or its numerator is ≤ 0 (negative EV, i.e. net cash above market cap). So **no negative multiple** is ever used;
- it is above the cap: **EV/Revenue 30x, EV/EBITDA 100x, P/E 100x** (a multiple equal to the cap is kept). Above these, the multiple reflects depressed earnings or bad data, not how the market prices the business.

The user can include or exclude **any** peer. An excluded peer stays in the table, and the statistics update without refetching. An NM multiple never enters the statistics, even for an included peer.

### Statistics and implied price
- Per multiple, over included peers with a meaningful value: **min, 25th percentile, median, 75th percentile, max**. Quartiles use linear interpolation at position (n − 1) × q, the same as Excel's `QUARTILE.INC` (`statistics.quantiles(method="inclusive")`).
- At least **3** meaningful values are needed; otherwise that multiple shows "too few peers" and gives no implied price.
- **Implied price.** EV multiples: EV = multiple × target's LTM metric → equity = EV + cash − debt → ÷ diluted shares, using the same bridge function as the DCF (`dcf.equity_value_from_ev`). P/E: equity = multiple × target's net income → ÷ diluted shares. Not applicable when the target's own metric is ≤ 0.
- **Range = 25th–75th percentile**, median as the midpoint. Upside = implied ÷ current − 1 (as in deviation #2). The target is never in its own peer set.

### Target metrics
- **Live tickers:** LTM from EDGAR (step 2), the live bridge and the current price.
- **Apple example:** the template's FY25 figures (revenue, EBIT, D&A) and its bridge (cash 132,420, debt 90,510, 14,681m shares, $263.8), so the comps and the DCF share one bridge on the football field. Net income FY25 comes from Apple's 10-K (not in the template). **Labelled in the UI:** peer multiples are today's, while the metrics are FY25 (to 27 Sep 2025). This date mismatch makes the comps range stale; load live AAPL for current comps.

### Peers
- **Suggestions:** a short curated list per ticker in `data/peers.py` (judgement calls, stated as such) plus free-text entry for any ticker. There is no reliable free source of peer sets, and SIC codes are too coarse.
- **Foreign peers** (20-F/40-F filers, or not on EDGAR at all) have no us-gaap 10-K/10-Q data. They use **Yahoo's multiples as a fallback**, labelled "Yahoo definitions", and are **excluded by default**: the user must include them deliberately.

### Data that can't be pulled reliably (flagged in the UI)
1. **Forward (NTM) multiples:** these need consensus estimates, which have no reliable free source. LTM only.
2. **Adjusted (non-GAAP) EBITDA and earnings:** only GAAP figures are available, so one-offs stay in. P/E is the most exposed; exclude distorted peers.
3. **Quarterly D&A with custom tags** (Microsoft, Alphabet): if quarterly D&A is missing, LTM EBITDA = LTM EBIT + last FY D&A, with a warning.
4. **Minority interest, preferred stock, equity stakes:** not in EV (matching the DCF bridge). A warning is shown if a peer's tagged minority interest is above 2% of its EV.
5. **Peer price missing on Yahoo:** the peer is dropped with a warning (no price fallback, as for the target).
6. **Financial companies** (SIC 6000–6799): rejected as peers, as in Phase 3.
7. **Recent IPOs and spin-offs:** without prior-year comparatives, no LTM can be built; the peer is flagged and left out.
8. **Stale filers:** a peer whose LTM ends more than 120 days before the newest in the set gets a warning.

---

## Summary: engine deviations from the template
| # | Template | Engine | Why |
|---|---|---|---|
| 1 | Cost of equity = (Rf + ERP) × β | Rf + β × ERP | CAPM error |
| 2 | Upside = current / implied − 1 | implied / current − 1 | Formula reversed |
| 3 | Scenario selector: anything ≠ 1, 2 → Downside | Validate ∈ {1, 2, 3} | Avoid silent errors |
| 4 | Duplicated / recalculated inputs across tabs | Single source of truth | Integrity |
| 5 | Sensitivity table stored as values, on fixed absolute axes (WACC 7–11%, g −0.5–4.5%, 0.5% steps) | Recalculated live; axes centred on the base case (default 9 × 9: WACC ±2% in 0.5% steps, g ±1% in 0.25% steps, steps adjustable) | Consistency: the centre cell always equals the headline price |
| 6 | Valuation date implicit | Explicit input (defaults to last FY end for the Apple example, today for live tickers) with stub period; end-of-year default, mid-year toggle (Gordon TV at N − 0.5 when on) | Correctness |
| 7 | R&D % and SG&A % of OpEx typed separately | R&D % is the only input; SG&A = OpEx − R&D | One input, split always sums to OpEx (template rows sum to 100%, so results are equivalent) |
| 8 | SBC always added back | `include_sbc_addback` toggle, **default True** (= template). False drops SBC from UFCF, treating it as a cash cost | SBC add-back is debatable (§6). Default reproduces the template exactly |
| 9 | WACC weights typed as rounded % (97.7 / 2.3) | Calculated from market cap and debt ($3.88T, $90,510M) | Weights stay consistent with the market inputs; corrected WACC 8.7597% (8.7587% with the template's weights) |

Everything else (revenue build, margins, NOPAT, D&A, SBC add-back, WC as % of Δrevenue added as cash inflow, capex, end-of-year discounting, Gordon TV at 3%, EV → equity bridge) follows the template exactly.

**Test fixtures:** match the template exactly through UFCF (within rounding), then use hand-calculated corrected values for WACC (8.7597% with market-value weights; 8.7587% with the template's rounded weights), EV (3,061,522) and implied price ($211.39, engine full chain). Also keep a "template mode" test: with the template's WACC of 9.17%, the engine should reproduce $196.8.

---

## Open questions
- [x] Sensitivity grid is pasted values (stale)
- [x] Cash 132,420: includes long-term marketable securities? **Yes**: 35,934 + 18,763 + 77,723 at FY25 (§13, checked against EDGAR)
- [x] Shares 14,681m: basic or diluted? **Basic**, the cover-page count from the Q1 FY26 10-Q. Debt 90,510 is from the same 10-Q (§13)
- [x] Revenue (P) growth row: nested IF on the Assumptions selector
- [x] Scenario inputs live on Assumptions. The Revenue (P) copies are unused hardcodes.
- [x] Revenue (P) FY25 is hardcoded, not linked to Revenue (H)
- [x] 2035 rates filled in
- [ ] Revenue (H) formulas (growth, total), still 🟡. Low priority, the numbers reconcile.
- [x] Margin rows are typed in (GM at 1 dp; OM and SG&A/R&D with hidden decimals)
- [x] SG&A % is typed in, not a formula
- [ ] (Optional, deferred) Full-precision values for Base OM and R&D rows, for exact test matching. Decided to use 1-dp inputs with widened tolerances instead (see §3 "Testing tolerance").
- [x] NOPAT tab rows 20–27: recalculated locally (same formulas), not linked to Costs
- [x] D&A and SBC are % of total net sales
- [x] Capex is % of total net sales
- [x] "% change in working capital" = 8% of the change in revenue
- [x] Change in WC is **added** in UFCF (cash flow statement sign: positive = inflow)
- [x] SBC is **added back** in UFCF
- [x] WACC formula confirmed as (Rf + ERP) × β, a CAPM error. Engine uses correct CAPM.
- [x] WACC inputs are typed at displayed precision (only Rf has hidden decimals: 4.25%)
- [x] End-of-year discounting confirmed
- [x] Terminal value: Gordon growth only (g = 3%); exit multiple shown as implied (14.0x)
