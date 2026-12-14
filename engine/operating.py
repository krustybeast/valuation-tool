"""Operating build: margins → gross profit, EBIT, R&D/SG&A split, unlevered taxes, NOPAT.

methodology.md §3 (cost assumptions), §4 (Costs), §5 (NOPAT).

    Gross profit_t = Revenue_t × GM_t                 GM from the selected scenario
    COGS_t         = Revenue_t − Gross profit_t
    EBIT_t         = Revenue_t × OM_t                 OM from the selected scenario
    OpEx_t         = Gross profit_t − EBIT_t          a plug: EBIT is driven by the margin directly
    R&D_t          = OpEx_t × R&D share_t             display only; does not affect EBIT or NOPAT
    SG&A_t         = OpEx_t − R&D_t                   deviation #7 (template types a separate SG&A %)
    Taxes_t        = EBIT_t × tax rate_t              unlevered: tax on EBIT as if debt-free
    NOPAT_t        = EBIT_t − Taxes_t

EBIT is calculated once, here (deviation #4: the template recalculates it on the
NOPAT tab). All margins and cost ratios are % of **total** revenue.

If EBIT is negative, taxes are negative too (a tax credit), exactly as the
template's `=EBIT × t` formula behaves. Real-world loss-makers may not get the
credit immediately (NOLs); revisit if the app values loss-making companies.

Units: $M. Rates are decimals (0.329 = 32.9%).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.scenarios import ScenarioRow


@dataclass(frozen=True)
class OperatingAssumptions:
    gross_margin: ScenarioRow
    operating_margin: ScenarioRow
    rd_share_of_opex: tuple[float, ...]  # R&D as % of OpEx; SG&A gets the rest
    tax_rate: tuple[float, ...]  # single case, no scenarios (as in the template)

    def __post_init__(self) -> None:
        object.__setattr__(self, "rd_share_of_opex", tuple(float(x) for x in self.rd_share_of_opex))
        object.__setattr__(self, "tax_rate", tuple(float(x) for x in self.tax_rate))

        lengths = {
            len(self.gross_margin),
            len(self.operating_margin),
            len(self.rd_share_of_opex),
            len(self.tax_rate),
        }
        if len(lengths) != 1:
            raise ValueError(
                "Gross margin, operating margin, R&D share and tax rate rows must have the "
                f"same number of years, got {len(self.gross_margin)}, {len(self.operating_margin)}, "
                f"{len(self.rd_share_of_opex)}, {len(self.tax_rate)}"
            )

        gm, om = self.gross_margin.values, self.operating_margin.values
        for t, (g, o) in enumerate(zip(gm, om)):
            if g > 1:
                raise ValueError(f"Year {t + 1}: gross margin {g:.2%} must be <= 100%")
            if o > g:
                raise ValueError(
                    f"Year {t + 1}: operating margin {o:.2%} exceeds gross margin {g:.2%} "
                    "(implies negative operating expenses)"
                )
        if any(not 0 <= s <= 1 for s in self.rd_share_of_opex):
            raise ValueError("R&D share of OpEx must be between 0% and 100%")
        if any(not 0 <= r < 1 for r in self.tax_rate):
            raise ValueError("Tax rate must be >= 0% and < 100%")

    def __len__(self) -> int:
        return len(self.tax_rate)


@dataclass(frozen=True)
class OperatingProjection:
    gross_margin: tuple[float, ...]
    gross_profit: tuple[float, ...]
    cogs: tuple[float, ...]
    operating_margin: tuple[float, ...]
    ebit: tuple[float, ...]  # "Operating income" in the template
    opex: tuple[float, ...]
    rd: tuple[float, ...]
    sga: tuple[float, ...]
    tax_rate: tuple[float, ...]
    taxes: tuple[float, ...]
    nopat: tuple[float, ...]


@dataclass(frozen=True)
class HistoricalOperating:
    gross_profit: tuple[float, ...]
    gross_margin: tuple[float, ...]
    ebit: tuple[float, ...]
    operating_margin: tuple[float, ...]
    tax_rate: tuple[float, ...]  # effective: taxes / EBIT
    nopat: tuple[float, ...]


def project_operating(
    revenue_totals: Sequence[float], assumptions: OperatingAssumptions
) -> OperatingProjection:
    """Project the operating lines from total revenue and the selected margin scenarios."""
    revenue = tuple(float(r) for r in revenue_totals)
    if len(revenue) != len(assumptions):
        raise ValueError(
            f"Revenue has {len(revenue)} years but operating assumptions have {len(assumptions)}"
        )
    if any(r <= 0 for r in revenue):
        raise ValueError("Projected revenue must be > 0 in every year")

    gm = assumptions.gross_margin.values
    om = assumptions.operating_margin.values
    tax_rate = assumptions.tax_rate

    gross_profit = tuple(r * g for r, g in zip(revenue, gm))
    cogs = tuple(r - gp for r, gp in zip(revenue, gross_profit))
    ebit = tuple(r * o for r, o in zip(revenue, om))
    opex = tuple(gp - e for gp, e in zip(gross_profit, ebit))
    rd = tuple(x * s for x, s in zip(opex, assumptions.rd_share_of_opex))
    sga = tuple(x - r for x, r in zip(opex, rd))
    taxes = tuple(e * t for e, t in zip(ebit, tax_rate))
    nopat = tuple(e - tx for e, tx in zip(ebit, taxes))

    return OperatingProjection(
        gross_margin=gm,
        gross_profit=gross_profit,
        cogs=cogs,
        operating_margin=om,
        ebit=ebit,
        opex=opex,
        rd=rd,
        sga=sga,
        tax_rate=tax_rate,
        taxes=taxes,
        nopat=nopat,
    )


def historical_operating(
    revenue_totals: Sequence[float],
    cogs: Sequence[float],
    rd: Sequence[float],
    sga: Sequence[float],
    taxes: Sequence[float],
) -> HistoricalOperating:
    """Historical GP, EBIT, margins, effective tax rate and NOPAT from reported figures.

    EBIT = GP − R&D − SG&A; tax rate = taxes / EBIT; NOPAT = EBIT − taxes.
    """
    series = [tuple(float(x) for x in s) for s in (revenue_totals, cogs, rd, sga, taxes)]
    if len({len(s) for s in series}) != 1:
        raise ValueError("Historical revenue, COGS, R&D, SG&A and taxes must have the same length")
    revenue, cogs_, rd_, sga_, taxes_ = series
    if not revenue:
        raise ValueError("Historical series must not be empty")
    if any(r <= 0 for r in revenue):
        raise ValueError("Historical revenue must be > 0 in every year")

    gross_profit = tuple(r - c for r, c in zip(revenue, cogs_))
    ebit = tuple(gp - a - b for gp, a, b in zip(gross_profit, rd_, sga_))
    if any(e == 0 for e in ebit):
        raise ValueError("Historical EBIT is zero in some year; effective tax rate undefined")

    return HistoricalOperating(
        gross_profit=gross_profit,
        gross_margin=tuple(gp / r for gp, r in zip(gross_profit, revenue)),
        ebit=ebit,
        operating_margin=tuple(e / r for e, r in zip(ebit, revenue)),
        tax_rate=tuple(tx / e for tx, e in zip(taxes_, ebit)),
        nopat=tuple(e - tx for e, tx in zip(ebit, taxes_)),
    )
