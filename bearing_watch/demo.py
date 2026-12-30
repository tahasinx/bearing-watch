"""Nine invented machines of an invented paper mill, measured once a day for the last months."""

from datetime import UTC, date, datetime, timedelta

import numpy as np
from sqlalchemy import select

from . import watch
from .auth import hash_password
from .db import Database, Machine, Service, User
from .fleet import CATALOGUE, RATE, Life, measure
from .model import Model

PASSWORD = "bearing-demo"
SHARED = ("engineer@demo.test", "viewer@demo.test")

# code, name, place, bearing, speed, defect, days the damage has been there (None: sound), days it will still last
PLANT = [
    ("FAN-03", "Exhaust fan 3", "Drying section", "22212", 980, "outer", 41, 6),
    ("PMP-11", "Stock pump 11", "Pulp mill", "6309", 1480, "inner", 30, 21),
    ("PMP-12", "Stock pump 12", "Pulp mill", "6309", 1480, "inner", None, 0),
    ("CNV-02", "Bale conveyor", "Yard", "6208", 740, "ball", 22, 24),
    ("MTR-07", "Refiner motor", "Pulp mill", "6312", 1480, "outer", None, 0),
    ("BLW-01", "Vacuum blower", "Paper machine", "7210", 2950, "outer", 12, 40),
    ("PMP-20", "Cooling water pump", "Utilities", "6208", 2950, "inner", None, 0),
    ("FAN-01", "Hood fan 1", "Drying section", "22212", 980, "outer", None, 0),
    ("MTR-02", "Winder motor", "Finishing", "6205", 1770, "inner", None, 0),
]

# Bearings that were opened before the time shown here, and what the app had said.
OPENED = [
    ("MTR-07", 210, "outer", "outer", "act", 3, 11, False, "Spalling on the outer race, two balls marked."),
    ("FAN-01", 160, "inner", "inner", "act", 0, 7, False, "Inner race cracked. Changed during the planned stop."),
    ("PMP-12", 130, "ball", "outer", "act", 5, 16, False, "One ball pitted, races still good."),
    ("PMP-20", 98, "none", None, "watch", 28, 60, False, "Bearing was fine. The coupling was out of line."),
    ("MTR-02", 84, "outer", "outer", "act", 2, 9, False, "Damage exactly where it was expected."),
]


def fill(db: Database, model: Model, days: int = 75) -> None:
    rng = np.random.default_rng(4)
    with db.session() as s:
        if s.scalar(select(User)):
            return
        s.add_all(
            [
                User(email=SHARED[0], name="Mira Lind", role="engineer", password=hash_password(PASSWORD)),
                User(email=SHARED[1], name="Jonas Ek", role="viewer", password=hash_password(PASSWORD)),
            ]
        )
        today = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
        for index, (code, name, place, kind, rpm, defect, ago, left) in enumerate(PLANT):
            b = CATALOGUE[kind]
            onset = days - ago if ago else 10_000
            life = Life(
                kind,
                rpm,
                defect,
                onset,
                onset + (ago or 0) + left,
                rng.uniform(0.7, 2.0),
                rng.uniform(0.3, 0.6),
                rng.uniform(2800, 4200),
                rng.uniform(0.025, 0.05),
                rng.uniform(18, 32),
                2.6,
            )
            machine = Machine(
                code=code,
                name=name,
                place=place,
                bearing=kind,
                balls=b.balls,
                ball_mm=b.ball_mm,
                pitch_mm=b.pitch_mm,
                angle_deg=b.angle_deg,
                rpm=rpm,
                since=today - timedelta(days=days + 1),
            )
            s.add(machine)
            s.flush()
            for day in range(days + 1):
                signal, speed, warm = measure(life, day, rng)
                watch.take_in(
                    s,
                    model,
                    machine,
                    signal,
                    RATE,
                    speed,
                    warm,
                    today - timedelta(days=days - day, minutes=int(rng.integers(0, 40)) + index),
                )
        # Bearings that were opened before the time shown here.
        by_code = {m.code: m for m in s.scalars(select(Machine))}
        for code, ago, found, said, state, low, high, failed, note in OPENED:
            s.add(
                Service(
                    machine_id=by_code[code].id,
                    on=date.today() - timedelta(days=ago),
                    by="Mira Lind",
                    found=found,
                    note=note,
                    said=said,
                    said_state=state,
                    low=low,
                    high=high,
                    failed=failed,
                )
            )
