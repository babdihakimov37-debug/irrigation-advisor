"""Transparent rule-based irrigation advisory (proposal Section 8). Pure functions - no database access.

R0 data checks -> R1 root-zone state -> R2 projected depletion (ETc, effective rain) -> R3/R4/R5 classes.
Missing, stale or implausible inputs NEVER produce an irrigate/postpone output (no imputation).
Dr1 is rounded to 6 decimals before classification so that boundary values behave exactly (and testably).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Mapping, Sequence

CONSIDER = "CONSIDER IRRIGATION"
POSTPONE = "POSTPONE IRRIGATION"
REVIEW = "REVIEW FIELD CONDITIONS"
RECOMMENDATIONS = (CONSIDER, POSTPONE, REVIEW)
REASONS = ("DEPLETION_AT_OR_ABOVE_RAW", "ADEQUATE_MOISTURE", "RAIN_FORECAST", "BORDERLINE",
           "MISSING", "STALE", "IMPLAUSIBLE")
# soil layers of the provider [m]: 0-7 cm, 7-28 cm, 28-100 cm
LAYERS = ((0.0, 0.07), (0.07, 0.28), (0.28, 1.00))


@dataclass(frozen=True)
class RuleParams:
    """All rule thresholds in one immutable object (stored as a row of `ruleset_parameters`, version v1).

    Values are the approved assumptions for early-stage winter wheat on loam (FAO-56, proposal §3). They are
    parameters, not hidden constants, so the sensitivity analysis can vary them with `with_(...)`.
    """
    ruleset_version: str = "v1"
    kc: float = 0.40                 # crop coefficient: crop water use = Kc x ET0 (early-stage winter wheat)
    zr_m: float = 0.50               # effective root depth [m]
    theta_fc: float = 0.25           # field capacity [m3/m3]: the "full" soil-water content for loam
    theta_wp: float = 0.12           # wilting point [m3/m3]: below this the plant cannot extract water
    p_depletion: float = 0.55        # share of TAW that can be used before the crop is stressed (RAW = p x TAW)
    rain_threshold_mm: float = 5.0   # rain below 5 mm/day is treated as ineffective (Pe = 0)
    rain_efficiency: float = 0.8     # share of rain >= 5 mm that reaches the root zone (Pe = 0.8 x P)
    borderline_fraction: float = 0.70  # Dr1 between 0.70 x RAW and RAW -> REVIEW (borderline band)
    # Pre-registered in the proposal (§8) before any data were seen. Do not tune it after looking at results: on
    # 3 Dec three sites missed it by 0.1 h and stay STALE (ADR-011). Practical meaning: a target day is usable only if
    # a snapshot is received 07:00-13:00 UTC on D-1 (cutoff 13:00 UTC = 18:00 Asia/Tashkent).
    stale_hours: float = 6.0
    min_valid_hours: int = 22        # R0: a day needs >= 22 of 24 valid hourly values for each required variable
    et0_max_mm_day: float = 15.0     # R0 plausibility limit for daily ET0
    sm_max: float = 0.60             # R0 plausibility limit for soil moisture [m3/m3]

    @property
    def taw_mm(self) -> float:
        """Total available water [mm] = 1000 x (theta_FC - theta_WP) x Zr  ->  1000 x 0.13 x 0.5 = 65 mm."""
        return 1000.0 * (self.theta_fc - self.theta_wp) * self.zr_m

    @property
    def raw_mm(self) -> float:
        """Readily available water [mm] = p x TAW  ->  0.55 x 65 = 35.75 mm (the CONSIDER threshold)."""
        return self.p_depletion * self.taw_mm

    @property
    def borderline_mm(self) -> float:
        """Lower edge of the borderline band = 0.70 x RAW = 25.0 mm."""
        return self.borderline_fraction * self.raw_mm

    def with_(self, **changes) -> "RuleParams":
        return replace(self, **changes)

    @classmethod
    def from_row(cls, row: Mapping) -> "RuleParams":
        return cls(ruleset_version=row["ruleset_version"], kc=row["kc"], zr_m=row["zr_m"], theta_fc=row["theta_fc"],
                   theta_wp=row["theta_wp"], p_depletion=row["p_depletion"],
                   rain_threshold_mm=row["rain_threshold_mm"], rain_efficiency=row["rain_efficiency"],
                   borderline_fraction=row["borderline_fraction"], stale_hours=row["stale_hours"],
                   min_valid_hours=row["min_valid_hours"], et0_max_mm_day=row["et0_max_mm_day"], sm_max=row["sm_max"])


def layer_weights(zr_m: float) -> tuple[float, float, float]:
    """Share of the root zone [0, Zr] occupied by each provider layer (0.07, 0.21, 0.22 for Zr = 0.5 m)."""
    return tuple(max(0.0, min(hi, zr_m) - lo) / zr_m for lo, hi in LAYERS)  # type: ignore[return-value]


def root_zone_theta(sm: Sequence[float], zr_m: float) -> float:
    """R1: depth-weighted root-zone soil moisture  (0.07*t1 + 0.21*t2 + 0.22*t3) / 0.50  for Zr = 0.5 m."""
    return sum(w * v for w, v in zip(layer_weights(zr_m), sm))


@dataclass(frozen=True)
class RuleInputs:
    et0_mm_day: float | None
    precip_mm: float | None
    sm: tuple[float | None, float | None, float | None]      # soil moisture at the cutoff, 3 layers
    n_valid_et0: int = 24
    n_valid_precip: int = 24
    n_valid_soil: int = 24                                    # min over the three layers
    age_hours: float | None = 0.0                             # cutoff minus snapshot receipt (None = no snapshot)


@dataclass(frozen=True)
class Decision:
    recommendation: str
    reason_code: str
    theta_rz: float | None = None
    dr0_mm: float | None = None
    etc_mm: float | None = None
    pe_mm: float | None = None
    dr1_mm: float | None = None
    dr1_no_rain_mm: float | None = None
    raw_mm: float | None = None
    detail: str = ""

    @property
    def decided(self) -> bool:
        return self.reason_code not in ("MISSING", "STALE", "IMPLAUSIBLE")


def classify(dr1: float, params: RuleParams) -> str:
    """R3/R4/R5 on a (rounded) projected depletion."""
    if dr1 >= round(params.raw_mm, 6):
        return CONSIDER
    if dr1 >= round(params.borderline_mm, 6):
        return REVIEW
    return POSTPONE


def projected_depletion(inp: RuleInputs, params: RuleParams, with_rain: bool = True) -> tuple[float, float, float, float, float]:
    """R1 + R2 -> (theta_rz, Dr0, ETc, Pe, Dr1).

    A simple one-day soil-water balance: how far below field capacity will the root zone be at the end of day D?
    `with_rain=False` repeats the calculation without the rain term (used for the RAIN_FORECAST reason and Q3).
    """
    # R1: current state. Depletion Dr0 = water missing from the root zone now (0 when at or above field capacity).
    theta = root_zone_theta(inp.sm, params.zr_m)                       # type: ignore[arg-type]
    dr0 = 1000.0 * params.zr_m * max(0.0, params.theta_fc - theta)
    # R2: tomorrow's crop water use (ETc) increases depletion ...
    etc = params.kc * inp.et0_mm_day                                   # type: ignore[operator]
    # ... and effective rain (Pe) decreases it; small rain (< 5 mm) is ignored.
    p = inp.precip_mm or 0.0
    pe = params.rain_efficiency * p if (with_rain and p >= params.rain_threshold_mm) else 0.0
    # Projected end-of-day depletion, kept inside the physical range [0, TAW].
    dr1 = min(params.taw_mm, max(0.0, dr0 + etc - pe))
    return theta, dr0, etc, pe, round(dr1, 6)


def check_inputs(inp: RuleInputs, params: RuleParams) -> tuple[str, str] | None:
    """R0. Returns (reason_code, detail) when the day must go to REVIEW, else None. Order: MISSING, STALE, IMPLAUSIBLE."""
    required_missing = (
        inp.et0_mm_day is None or inp.precip_mm is None or any(v is None for v in inp.sm)
        or inp.n_valid_et0 < params.min_valid_hours or inp.n_valid_precip < params.min_valid_hours
        or inp.n_valid_soil < params.min_valid_hours)
    if required_missing or inp.age_hours is None:
        return "MISSING", "required hourly ET0, precipitation or soil moisture absent or < %d valid hours" % params.min_valid_hours
    if inp.age_hours > params.stale_hours:
        return "STALE", f"snapshot is {inp.age_hours:.1f} h older than the cutoff (limit {params.stale_hours:g} h)"
    if not (0.0 <= inp.et0_mm_day <= params.et0_max_mm_day):                       # type: ignore[operator]
        return "IMPLAUSIBLE", f"daily ET0 {inp.et0_mm_day:.2f} mm outside 0..{params.et0_max_mm_day:g}"
    if inp.precip_mm < 0:                                                           # type: ignore[operator]
        return "IMPLAUSIBLE", "negative precipitation"
    if any(not (0.0 <= v <= params.sm_max) for v in inp.sm):                        # type: ignore[operator]
        return "IMPLAUSIBLE", f"soil moisture outside 0..{params.sm_max:g} m3/m3"
    return None


def decide(inp: RuleInputs, params: RuleParams = RuleParams()) -> Decision:
    """Main entry point: apply R0-R5 to one site-day and return the recommendation with all numbers behind it."""
    # R0 first: unreliable data always give REVIEW with a reason code - never a guessed CONSIDER/POSTPONE.
    problem = check_inputs(inp, params)
    if problem:
        reason, detail = problem
        return Decision(REVIEW, reason, raw_mm=params.raw_mm, detail=detail)
    theta, dr0, etc, pe, dr1 = projected_depletion(inp, params, with_rain=True)
    _, _, _, _, dr1_dry = projected_depletion(inp, params, with_rain=False)
    cls = classify(dr1, params)
    common = dict(theta_rz=theta, dr0_mm=dr0, etc_mm=etc, pe_mm=pe, dr1_mm=dr1, dr1_no_rain_mm=dr1_dry, raw_mm=params.raw_mm)
    if cls == CONSIDER:
        return Decision(CONSIDER, "DEPLETION_AT_OR_ABOVE_RAW", **common)
    if cls == REVIEW:
        return Decision(REVIEW, "BORDERLINE", **common)
    # POSTPONE: was it the rain term that moved the day out of the borderline / irrigate range?
    reason = "RAIN_FORECAST" if classify(dr1_dry, params) != POSTPONE else "ADEQUATE_MOISTURE"
    return Decision(POSTPONE, reason, **common)


def class_without_rain(inp: RuleInputs, params: RuleParams = RuleParams()) -> str | None:
    """Recommendation class if the precipitation term were ignored (Q3 / SQL S5); None when R0 fails."""
    if check_inputs(inp, params):
        return None
    return classify(projected_depletion(inp, params, with_rain=False)[4], params)


def inputs_dict(inp: RuleInputs, params: RuleParams) -> dict:
    return {"inputs": asdict(inp), "params": asdict(params), "taw_mm": params.taw_mm, "raw_mm": params.raw_mm}
