"""The work of the app: take in a measurement, judge the machine, raise an alert, and learn from what was found."""

import zlib
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from .db import Alert, Machine, Measurement, Service
from .errors import RuleError
from .model import BASELINE, Model, Reading, state, trends
from .signals import DEFECTS, Bearing, diagnose, envelope_spectrum, features, spectrum

KEEP_SIGNALS = 30
RANK = {"new": 0, "good": 0, "watch": 1, "act": 2}


def pack(signal: np.ndarray) -> bytes:
    return zlib.compress(np.asarray(signal, dtype="<f4").tobytes(), 6)


def unpack(stored: bytes) -> np.ndarray:
    return np.frombuffer(zlib.decompress(stored), dtype="<f4").astype(float)


def bearing_of(m: Machine) -> Bearing:
    return Bearing(m.balls, m.ball_mm, m.pitch_mm, m.angle_deg)


def readings_of(rows: Sequence[Measurement]) -> list[Reading]:
    start = rows[0].at if rows else None
    return (
        [
            Reading(
                (r.at - start).total_seconds() / 86400,
                r.velocity,
                r.impacts,
                r.kurtosis,
                r.crest,
                r.knock_outer,
                r.knock_inner,
                r.knock_ball,
                r.temperature,
            )
            for r in rows
        ]
        if start
        else []
    )


def current(db: Session, machine: Machine) -> list[Measurement]:
    """Measurements of the bearing that is in the machine now."""
    return list(
        db.scalars(
            select(Measurement).where(Measurement.machine_id == machine.id, Measurement.at >= machine.since).order_by(Measurement.at)
        )
    )


def take_in(
    db: Session,
    model: Model,
    machine: Machine,
    samples: Sequence[float] | np.ndarray,
    rate: float,
    rpm: float | None,
    temperature: float | None,
    at: datetime,
    pass_on: bool = False,
) -> Measurement:
    if at > datetime.now(UTC) + timedelta(minutes=5):
        raise RuleError("reading.future")
    if at < machine.since:
        raise RuleError("reading.old")
    signal = np.asarray(samples, dtype=float)
    try:
        found = features(signal, rate, bearing_of(machine), rpm or machine.rpm)
    except ValueError as e:
        raise RuleError(f"reading.{e.args[0]}") from e
    row = Measurement(
        machine_id=machine.id,
        at=at,
        rpm=rpm or machine.rpm,
        rate=rate,
        temperature=temperature,
        **found,
        defect=None,
        state="new",
        low=None,
        middle=None,
        high=None,
        signal=pack(signal),
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as e:
        raise RuleError("reading.twice") from e
    judge(db, model, machine, pass_on)
    _forget_old_signals(db, machine)
    return row


def judge(db: Session, model: Model, machine: Machine, pass_on: bool = False) -> None:
    """Looks at the machine as of its newest measurement. A late one fills in the history and changes no verdict of its own."""
    rows = current(db, machine)
    if not rows:
        machine.state = "new"
        return
    readings, last = readings_of(rows), rows[-1]
    forecast = model.forecast(readings)
    now = state(readings, forecast, machine.watch_mm_s, machine.act_mm_s, machine.state)
    # Three days in a row are a better witness than one.
    votes = [diagnose({f"knock_{k}": getattr(r, f"knock_{k}") for k in DEFECTS}) for r in rows[-5:]]
    last.defect = max(set(votes), key=votes.count) if len(rows) > BASELINE else None
    last.state = machine.state = now
    if forecast:
        last.low, last.middle, last.high = forecast.low, forecast.middle, forecast.high
    _alert(db, machine, last, pass_on)


def _alert(db: Session, machine: Machine, row: Measurement, pass_on: bool) -> None:
    open_one = db.scalar(select(Alert).where(Alert.machine_id == machine.id, Alert.ended_at.is_(None)))
    if RANK[row.state] == 0:
        if open_one:
            open_one.ended_at = row.at
        return
    if open_one and RANK[row.state] <= RANK[open_one.state]:
        open_one.low, open_one.high, open_one.defect = row.low, row.high, row.defect or open_one.defect
        return
    if open_one:
        open_one.ended_at = row.at
    db.add(
        Alert(
            machine_id=machine.id,
            state=row.state,
            defect=row.defect,
            low=row.low,
            high=row.high,
            at=row.at,
            passed_on=False if pass_on and row.state == "act" else None,
        )
    )


def _forget_old_signals(db: Session, machine: Machine) -> None:
    """The figures stay for good. Raw signals are large, so only the newest are kept."""
    old = db.scalars(
        select(Measurement)
        .where(Measurement.machine_id == machine.id, Measurement.signal.is_not(None))
        .order_by(Measurement.at.desc())
        .offset(KEEP_SIGNALS)
    )
    for row in old:
        row.signal = None


def replace(db: Session, model: Model, machine: Machine, by: str, on: date, found: str, note: str, failed: bool) -> Service:
    start = datetime(on.year, on.month, on.day, tzinfo=UTC)
    if on > datetime.now(UTC).date() + timedelta(days=1):
        raise RuleError("service.future")
    if start < machine.since - timedelta(days=1):
        raise RuleError("service.old")
    # What was measured on the day of the work still belongs to the old bearing.
    last = db.scalar(
        select(Measurement)
        .where(Measurement.machine_id == machine.id, Measurement.at >= machine.since, Measurement.at < start + timedelta(days=1))
        .order_by(Measurement.at.desc())
    )
    row = Service(
        machine_id=machine.id,
        on=on,
        by=by,
        found=found,
        note=note,
        failed=failed,
        said=last.defect if last else None,
        said_state=last.state if last else "new",
        low=last.low if last else None,
        high=last.high if last else None,
    )
    db.add(row)
    machine.since = max(start, last.at + timedelta(seconds=1)) if last else start
    for alert in db.scalars(select(Alert).where(Alert.machine_id == machine.id, Alert.ended_at.is_(None))):
        alert.ended_at = machine.since
        if alert.passed_on is False:
            alert.passed_on = None
    judge(db, model, machine)
    return row


def spectra(db: Session, machine: Machine, measurement_id: int) -> dict:
    row = db.scalar(
        select(Measurement)
        .where(Measurement.id == measurement_id, Measurement.machine_id == machine.id)
        .options(undefer(Measurement.signal))
    )
    if row is None:
        raise RuleError("notFound.reading", status=404)
    if row.signal is None:
        raise RuleError("reading.gone", KEEP_SIGNALS)
    signal = unpack(row.signal)
    known = bearing_of(machine).frequencies(row.rpm)
    frequency, amplitude = envelope_spectrum(signal, row.rate)
    top = min(3.6 * known["inner"], row.rate / 2)
    inside = (frequency > 0) & (frequency <= top)
    all_f, all_a = spectrum(signal, row.rate)
    # Peaks matter, so each point of the thinned-out picture is the highest of those it stands for.
    step = max(1, len(all_f) // 500)
    usable = len(all_f) // step * step
    cut = signal[: int(row.rate * 0.25)]
    # The lowest and the highest value of every few samples, or the thinning would swallow the knocks.
    thin = max(1, len(cut) // 450)
    rows = cut[: len(cut) // thin * thin].reshape(-1, thin)
    wave = [[(i + part / 2) * thin / row.rate * 1000, v] for i, r in enumerate(rows) for part, v in enumerate((r.min(), r.max()))]
    return {
        "at": row.at,
        "rpm": row.rpm,
        "frequencies": known,
        "envelope": [[round(float(f), 1), round(float(a), 5)] for f, a in zip(frequency[inside], amplitude[inside], strict=True)],
        "spectrum": [
            [round(float(f), 1), round(float(a), 5)]
            for f, a in zip(all_f[:usable].reshape(-1, step)[:, 0], all_a[:usable].reshape(-1, step).max(axis=1), strict=True)
        ],
        "wave": [[round(t, 2), round(float(v), 3)] for t, v in wave],
    }


def reasons(rows: Sequence[Measurement]) -> list[dict]:
    """What changed most against the healthy machine, in plain figures."""
    readings = readings_of(rows)
    if trends(readings) is None:
        return []
    first, last = readings[:BASELINE], readings[-3:]

    def compare(name: str) -> tuple[float, float]:
        return tuple(float(np.median([getattr(r, name) for r in part if getattr(r, name) is not None] or [0])) for part in (first, last))  # type: ignore[return-value]

    out = [
        {"what": name, "before": b, "now": n, "times": n / b if b else None}
        for name in ("impacts", "velocity", "kurtosis")
        for b, n in [compare(name)]
    ]
    before, now = compare("temperature")
    if before and now:
        out.append({"what": "temperature", "before": before, "now": now, "times": None})
    return out


def track_record(db: Session) -> dict:
    """How the verdicts held up here, on real machines and not on simulated ones."""
    services = list(db.scalars(select(Service).order_by(Service.on.desc())))
    opened = [s for s in services if s.found in DEFECTS]
    return {
        "replaced": len(services),
        "opened": len(opened),
        "defect_right": sum(s.said == s.found for s in opened),
        "warned": sum(s.said_state == "act" for s in opened),
        "for_nothing": sum(s.found == "none" and s.said_state == "act" for s in services),
        "failed_unseen": sum(s.failed and RANK[s.said_state] == 0 for s in services),
        "measurements": db.scalar(select(func.count(Measurement.id))) or 0,
    }
