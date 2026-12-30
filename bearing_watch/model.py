"""How long a bearing will last, as a range and not as a promise.

The model never sees raw values, only how a machine changed against its own healthy days, so it carries over
between machines of different size and speed. Three gradient boosting models give the low, the middle and the
high estimate. Bearings the models have never seen then widen or narrow that range until it keeps its word.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from .fleet import CATALOGUE, RATE, history, random_life
from .signals import DEFECTS, diagnose, features

FOLDER = Path(__file__).parent
FLEET = FOLDER / "fleet.npz"
REPORT = FOLDER / "report.json"
HORIZON = 60.0  # Beyond this nobody can tell, so the answer is "more than 60 days".
BASELINE = 10  # Measurements of the healthy machine that everything later is compared with.
QUANTILES = (0.1, 0.5, 0.9)
COVERAGE = 0.8
INPUTS = (
    "impacts",
    "impacts_week",
    "impacts_fortnight",
    "peak",
    "kurtosis",
    "crest",
    "knock",
    "knock_week",
    "velocity",
    "temperature",
    "known_for",
)


@dataclass(frozen=True)
class Reading:
    day: float
    velocity: float
    impacts: float
    kurtosis: float
    crest: float
    knock_outer: float
    knock_inner: float
    knock_ball: float
    temperature: float | None = None


@dataclass(frozen=True)
class Forecast:
    low: float
    middle: float
    high: float


def _slope(days: np.ndarray, values: np.ndarray, back: float) -> float:
    recent = days >= days[-1] - back
    if recent.sum() < 3 or np.ptp(days[recent]) < 1:
        return 0.0
    return float(np.polyfit(days[recent] - days[-1], values[recent], 1)[0])


def trends(readings: Sequence[Reading]) -> np.ndarray | None:
    """What the model sees of a machine. None until its healthy state is known."""
    if len(readings) < BASELINE + 1:
        return None
    first, last = readings[:BASELINE], readings[-3:]
    days = np.array([r.day for r in readings])

    def usual(name: str) -> float:
        return float(np.median([getattr(r, name) for r in first]))

    impacts = np.log([r.impacts / usual("impacts") for r in readings])
    knock = np.array([max(r.knock_outer, r.knock_inner, r.knock_ball) for r in readings])
    warm = [r.temperature for r in first if r.temperature is not None]
    now_warm = [r.temperature for r in last if r.temperature is not None]
    known = next((days[-1] - d for d, k in zip(days[BASELINE:], knock[BASELINE:], strict=True) if k >= 6), 0.0)
    return np.array(
        [
            np.median(impacts[-3:]),
            _slope(days, impacts, 7),
            _slope(days, impacts, 14),
            impacts[BASELINE:].max(),
            np.median([r.kurtosis for r in last]),
            np.median([r.crest for r in last]),
            np.median(knock[-3:]),
            _slope(days, knock, 7),
            np.log(np.median([r.velocity for r in last]) / usual("velocity")),
            float(np.median(now_warm) - np.median(warm)) if warm and now_warm else np.nan,
            known,
        ]
    )


def simulate(lives: int, seed: int) -> dict[str, np.ndarray]:
    """Runs bearings to failure and keeps what was measured each day."""
    rng = np.random.default_rng(seed)
    rows, truth = [], []
    for index in range(lives):
        life = random_life(rng)
        for day, signal, rpm, temperature in history(life, rng):
            if BASELINE <= day < life.onset - 18:
                continue  # Quiet weeks teach nothing new and take most of the time.
            found = features(signal, RATE, CATALOGUE[life.bearing], rpm)
            rows.append([index, day, life.days - day, *found.values(), temperature])
            truth.append(DEFECTS.index(life.defect) if day >= life.onset else -1)
    return {"rows": np.array(rows, dtype=np.float32), "defect": np.array(truth, dtype=np.int8)}


def examples(fleet: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Every day of every bearing: what was visible, the days that were left, and which bearing it was."""
    X, y, group = [], [], []
    for index in np.unique(fleet[:, 0]):
        mine = fleet[fleet[:, 0] == index]
        readings = [Reading(float(r[1]), *(float(v) for v in r[3:])) for r in mine]
        for end in range(BASELINE + 1, len(readings) + 1):
            seen = trends(readings[:end])
            if seen is not None:
                X.append(seen)
                y.append(min(HORIZON, mine[end - 1][2]))
                group.append(index)
    return np.array(X), np.array(y), np.array(group)


class Model:
    def __init__(self, parts: list[HistGradientBoostingRegressor], widen: float) -> None:
        self._parts, self._widen = parts, widen

    @classmethod
    def fit(cls, X: np.ndarray, y: np.ndarray, calibrate_X: np.ndarray, calibrate_y: np.ndarray) -> "Model":
        parts = [
            HistGradientBoostingRegressor(
                loss="quantile", quantile=q, max_iter=220, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=40, random_state=0
            ).fit(X, y)
            for q in QUANTILES
        ]
        low, high = parts[0].predict(calibrate_X), parts[2].predict(calibrate_X)
        # Conformal calibration: how far outside the range did the truth lie, for bearings kept out of training?
        misses = np.maximum(low - calibrate_y, calibrate_y - high)
        return cls(parts, float(np.quantile(misses, COVERAGE)))

    def predict(self, X: np.ndarray) -> np.ndarray:
        raw = np.sort(np.column_stack([p.predict(X) for p in self._parts]), axis=1)
        raw[:, 0] -= self._widen
        raw[:, 2] += self._widen
        return np.clip(np.sort(raw, axis=1), 0, HORIZON)

    def forecast(self, readings: Sequence[Reading]) -> Forecast | None:
        seen = trends(readings)
        return None if seen is None else Forecast(*(float(v) for v in self.predict(seen[None])[0]))


def state(readings: Sequence[Reading], forecast: Forecast | None, watch: float, act: float, before: str = "") -> str:
    """good, watch or act. Limits on velocity are the machine's own; the rest is the same for every machine."""
    if not readings:
        return "new"
    velocity = float(np.median([r.velocity for r in readings[-3:]]))
    if velocity >= act:
        return "act"
    if forecast is None:
        return "watch" if velocity >= watch else "new"
    seen = trends(readings)
    knocking = sum(max(r.knock_outer, r.knock_inner, r.knock_ball) >= 6 for r in readings[-3:]) >= 2
    changed = seen is not None and seen[0] > np.log(1.5)
    # Once urgent, it takes more than a slightly longer forecast to calm down again.
    if knocking and changed and forecast.low <= (12 if before == "act" else 7):
        return "act"
    return "watch" if knocking or changed or velocity >= watch else "good"


def extrapolate(X: np.ndarray, failed_at: float) -> np.ndarray:
    """The rule of thumb to beat: a straight line through the last two weeks, on a logarithmic scale, to where bearings fail."""
    slope = np.maximum(X[:, 2], 1e-3)
    return np.clip((failed_at - X[:, 0]) / slope, 0, HORIZON)


def evaluate(model: Model, fleet: np.ndarray, defects: np.ndarray, failed_at: float) -> dict:
    """Only on bearings that took no part in training or calibration."""
    X, y, group = examples(fleet)
    told = model.predict(X)
    close = y < HORIZON
    late = y <= 14
    warnings, early, quiet_days, false_alarms, right, wrong, silent = [], 0, 0, 0, 0, 0, 0
    for index in np.unique(fleet[:, 0]):
        mine = fleet[fleet[:, 0] == index]
        readings = [Reading(float(r[1]), *(float(v) for v in r[3:])) for r in mine]
        truth = defects[fleet[:, 0] == index]
        first, now = None, ""
        for end in range(BASELINE + 1, len(readings) + 1):
            now = state(readings[:end], model.forecast(readings[:end]), 4.5, 7.1, now)
            if truth[end - 1] < 0:
                quiet_days += 1
                false_alarms += now != "good"
            elif now == "act" and first is None:
                first = float(mine[end - 1][2])
        warnings.append(first)
        early += first is not None and first >= 3
        # Asked in the last two weeks, when a technician would open the machine.
        answers = [diagnose({f"knock_{k}": getattr(r, f"knock_{k}") for k in DEFECTS}) for r in readings[-14:]]
        named = max(set(answers), key=answers.count)
        right += named == DEFECTS[truth[-1]]
        silent += named is None
        wrong += named is not None and named != DEFECTS[truth[-1]]
    lives = len(warnings)
    given = [w for w in warnings if w is not None]
    curve = []
    for low, high in ((0, 7), (7, 14), (14, 21), (21, 30), (30, 45), (45, 60)):
        inside = (y >= low) & (y < high) & close
        curve.append(
            {
                "from": low,
                "to": high,
                "error": round(float(np.abs(told[inside, 1] - y[inside]).mean()), 1),
                "rule": round(float(np.abs(extrapolate(X[inside], failed_at) - y[inside]).mean()), 1),
            }
        )
    return {
        "bearings": lives,
        "days": len(y),
        "error": round(float(np.abs(told[close, 1] - y[close]).mean()), 1),
        "error_rule": round(float(np.abs(extrapolate(X[close], failed_at) - y[close]).mean()), 1),
        "error_guess": round(float(np.abs(np.median(y[close]) - y[close]).mean()), 1),
        "error_last_two_weeks": round(float(np.abs(told[late, 1] - y[late]).mean()), 1),
        "covered": round(float(((y >= told[:, 0]) & (y <= told[:, 2])).mean()), 3),
        "wanted": COVERAGE,
        "warned_three_days_before": early,
        "never_warned": lives - len(given),
        "median_warning_days": round(float(np.median(given)), 1),
        "quiet_days": quiet_days,
        "false_alarms": false_alarms,
        "defect_right": right,
        "defect_wrong": wrong,
        "defect_unknown": silent,
        "by_days_left": curve,
    }


def split(fleet: np.ndarray, defects: np.ndarray) -> tuple[tuple[np.ndarray, np.ndarray], ...]:
    """By bearing, never by day: tomorrow looks like today, so mixing days would let the model copy the answer."""
    last = int(fleet[:, 0].max()) + 1
    cuts = (0, int(last * 0.55), int(last * 0.75), last)
    return tuple(
        (fleet[(fleet[:, 0] >= a) & (fleet[:, 0] < b)], defects[(fleet[:, 0] >= a) & (fleet[:, 0] < b)])
        for a, b in zip(cuts, cuts[1:], strict=False)
    )


def train(report: bool = False) -> Model:
    """Fits in a few seconds from the stored fleet, so no trained file has to be trusted or kept in step."""
    with np.load(FLEET) as stored:
        parts = split(stored["rows"], stored["defect"])
    (learn, _), (calibrate, _), (test, truth) = parts
    model = Model.fit(*examples(learn)[:2], *examples(calibrate)[:2])
    if report:
        last_days = learn[learn[:, 2] <= 2]
        bases = {i: np.median(learn[(learn[:, 0] == i) & (learn[:, 1] < BASELINE)][:, 4]) for i in np.unique(learn[:, 0])}
        failed_at = float(np.median([np.log(r[4] / bases[r[0]]) for r in last_days]))
        found = evaluate(model, test, truth, failed_at)
        REPORT.write_text(
            json.dumps({"trained_on": len(np.unique(learn[:, 0])), "calibrated_on": len(np.unique(calibrate[:, 0])), **found}, indent=2)
            + "\n"
        )
    return model


if __name__ == "__main__":
    import sys

    if "--simulate" in sys.argv or not FLEET.exists():
        made = simulate(200, seed=2027)
        np.savez_compressed(FLEET, **made)
    train(report=True)
    print(REPORT.read_text())
