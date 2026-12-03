from dataclasses import asdict, dataclass
import json
import pandas as pd


@dataclass(frozen=True)
class Protocol:
    study_start: str = "2021-10-01"
    study_end: str = "2026-12-31"
    evaluation_start: str = "2023-01-01"
    holdout_start: str = "2025-01-01"
    lookback: int = 63
    horizon: int = 20
    loss_threshold: float = 0.10
    downside_target_daily: float = 0.0
    screening_profile: str = "research_30"
    financial_max_age_days: int = 400
    minimum_training_dates: int = 126
    minimum_training_rows: int = 300
    calibration_dates: int = 40
    refit_sessions: int = 20
    trees: int = 128
    max_depth: int = 6
    min_samples_leaf: int = 12
    random_state: int = 42
    rebalance_sessions: int = 5
    max_stock_weight: float = 0.10
    base_weight: str = "equal"
    exposure_policy: str = "mean_score"
    commission_bps: float = 5.0
    slippage_bps: float = 10.0
    initial_capital: float = 100000.0
    annual_sessions: int = 252
    cash_return_daily: float = 0.0
    # v1.1 (researcher decisions 03.12.2026, after the development run; the holdout stayed sealed):
    # loss event relative to the market, model features ranked within sector (the declared D4
    # remedy), and cash earning the participation-account profit-share rate (cash_returns.csv).
    event_definition: str = "absolute"
    feature_standardization: str = "none"
    cash_return_source: str = "constant"
    calibration: str = "pooled"
    # v1.1 (docs/ML_RISK_SPEC.md): the model forecasts next-horizon downside volatility (regression)
    # instead of classifying a loss event; AEWS then targets risk (exposure = min(1, target / forecast)).
    model_target: str = "loss_event"
    # ML_RISK_SPEC.md: "excluded" applies the pre-registered failure rule -- the risk model makes no
    # holdout predictions and no model-dependent (AEWS) portfolio is run; IEACS is tested model-free.
    risk_model: str = "use"
    # H0 (participation advantage). PROPOSED values: frozen only by the researcher/supervisor
    # before any H0 result is computed on real data.
    h0_weighting: str = "market_cap"
    h0_primary_risk: str = "downside_volatility"
    h0_margin_sharpe: float = 0.15
    h0_alpha: float = 0.05
    h0_bootstrap_block: int = 20
    h0_bootstrap_reps: int = 5000
    h0_min_group_size: int = 10

    def __post_init__(self):
        dates = [pd.Timestamp(x) for x in (
            self.study_start, self.evaluation_start, self.holdout_start, self.study_end
        )]
        if not dates[0] < dates[1] <= dates[2] <= dates[3]:
            raise ValueError("Require study_start < evaluation_start <= holdout_start <= study_end")
        if self.screening_profile not in {"research_30", "attested_membership"}:
            raise ValueError("Unknown screening profile")
        if self.base_weight not in {"equal", "market_cap"}:
            raise ValueError("Unknown base weight")
        if self.exposure_policy not in {"mean_score", "fully_invested"}:
            raise ValueError("Unknown exposure policy")
        for field in ("lookback", "horizon", "minimum_training_dates", "minimum_training_rows",
                      "calibration_dates", "refit_sessions", "trees", "max_depth",
                      "min_samples_leaf", "rebalance_sessions", "annual_sessions",
                      "financial_max_age_days"):
            if getattr(self, field) < 2:
                raise ValueError(f"{field} must be >= 2")
        if self.lookback < 10 or self.minimum_training_dates <= self.horizon:
            raise ValueError("Insufficient feature/training history")
        if not 0 < self.loss_threshold < 1 or not 0 < self.max_stock_weight <= 1:
            raise ValueError("Invalid loss threshold or position cap")
        if not 0 <= self.commission_bps <= 100 or not 0 <= self.slippage_bps <= 100:
            raise ValueError("Costs must be between 0 and 100 bps per traded notional")
        if self.initial_capital <= 0 or self.cash_return_daily <= -1:
            raise ValueError("Invalid capital or cash return")
        if self.event_definition not in {"absolute", "market_relative"}:
            raise ValueError("event_definition must be absolute or market_relative")
        if self.feature_standardization not in {"none", "sector_rank"}:
            raise ValueError("feature_standardization must be none or sector_rank")
        if self.model_target not in {"loss_event", "downside_vol"}:
            raise ValueError("model_target must be loss_event or downside_vol")
        if self.risk_model not in {"use", "excluded"}:
            raise ValueError("risk_model must be use or excluded")
        if self.calibration not in {"pooled", "sector"}:
            raise ValueError("calibration must be pooled or sector")
        if self.cash_return_source not in {"constant", "participation_rate"}:
            raise ValueError("cash_return_source must be constant or participation_rate")
        if self.h0_weighting not in {"market_cap", "equal"}:
            raise ValueError("h0_weighting must be market_cap or equal")
        if self.h0_primary_risk not in {"downside_volatility", "annual_volatility", "max_drawdown", "cvar_95"}:
            raise ValueError("Unknown h0_primary_risk")
        if not 0 <= self.h0_margin_sharpe < 1 or not 0 < self.h0_alpha < .5:
            raise ValueError("Invalid H0 margin or alpha")
        if self.h0_bootstrap_block < 1 or self.h0_bootstrap_reps < 200 or self.h0_min_group_size < 2:
            raise ValueError("Invalid H0 bootstrap or group-size settings")

    @classmethod
    def from_json(cls, text):
        return cls(**json.loads(text))

    def to_dict(self):
        return asdict(self)
