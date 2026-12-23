"""CompanyData: everything the app needs to value one company.

The app is company-agnostic: it draws its sidebar defaults, year labels and segment
expanders from a CompanyData, never from a specific company's module. Apple (the
methodology.md template) is one CompanyData (data/apple_example.apple_company());
live tickers will be another (Phase 3, data/edgar.py + data/market.py).

No network calls here. Units follow the engine: $M, millions of shares, $ per share.
"""

from __future__ import annotations

from dataclasses import dataclass

from engine.model import ModelInputs


@dataclass(frozen=True)
class CompanyData:
    name: str
    ticker: str
    data_source: str  # shown in the UI; also tells the Apple example apart from live AAPL
    historical_years: tuple[int, ...]  # fiscal-year labels, oldest first (e.g. 2021…2025)
    projection_years: tuple[int, ...]  # e.g. 2026…2035
    defaults: ModelInputs  # pre-filled sidebar values; every one stays editable
    # The template's own (wrong-CAPM) WACC, for "template mode". None hides the option:
    # only the template company has a template to reproduce.
    template_wacc: float | None = None
    # Where each figure came from: (item, value as shown, source). Empty for the example.
    sources: tuple[tuple[str, str, str], ...] = ()
    warnings: tuple[str, ...] = ()  # data gaps and fallbacks the user should check
    raw_beta: float | None = None  # raw beta (Yahoo's or calculated), shown beside the default
    raw_beta_source: str | None = None  # a few words on where the raw beta came from
    # "SG&A & other" when the historical SG&A plug includes other operating lines.
    sga_label: str = "SG&A"
    # Label for the bridge's share count. The engine field is diluted_shares either way;
    # the Apple example overrides this because the template's 14,681m count is basic.
    shares_label: str = "Diluted shares"
    shares_note: str | None = None  # optional help text shown on the shares input

    def __post_init__(self) -> None:
        object.__setattr__(self, "historical_years", tuple(self.historical_years))
        object.__setattr__(self, "projection_years", tuple(self.projection_years))
        object.__setattr__(self, "sources", tuple(tuple(row) for row in self.sources))
        object.__setattr__(self, "warnings", tuple(self.warnings))
        if not self.name or not self.ticker:
            raise ValueError("Company name and ticker must not be empty")
        n_hist = {len(s.historical) for s in self.defaults.segments}
        if n_hist != {len(self.historical_years)}:
            raise ValueError(
                f"{self.ticker}: {len(self.historical_years)} historical year labels but "
                f"segment history has {sorted(n_hist)} years"
            )
        n_proj = {len(s.growth) for s in self.defaults.segments}
        if n_proj != {len(self.projection_years)}:
            raise ValueError(
                f"{self.ticker}: {len(self.projection_years)} projection year labels but "
                f"growth rows have {sorted(n_proj)} years"
            )

    @property
    def key(self) -> str:
        """Identifies the loaded company; the app resets its inputs when this changes."""
        return f"{self.data_source}:{self.ticker}"
