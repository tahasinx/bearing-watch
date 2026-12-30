"""An invented fleet whose bearings really wear out.

Nobody has a hundred bearings to run to failure, so the model learns from simulated ones. The signals are built
the way damage makes them: every time a ball rolls over a pit, the metal rings and fades. What the simulation
leaves out is listed in the README; measure your own machines before you trust a number.
"""

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np

from .signals import DEFECTS, Bearing

RATE = 12_800.0
SAMPLES = 8192
CATALOGUE = {
    "6205": Bearing(9, 7.94, 39.04),
    "6208": Bearing(9, 12.0, 60.0),
    "6309": Bearing(8, 17.46, 72.5),
    "6312": Bearing(8, 22.22, 96.0),
    "7210": Bearing(14, 12.7, 70.0, 25.0),
    "22212": Bearing(17, 12.0, 85.0, 10.0),
}


@dataclass(frozen=True)
class Life:
    """One bearing from its first day to its last."""

    bearing: str
    rpm: float
    defect: str
    onset: int
    days: int
    unbalance: float
    noise: float
    resonance: float
    damping: float
    strength: float
    shape: float

    def damage(self, day: float) -> float:
        """0 is sound, 1 is failed. Damage starts late and then feeds on itself."""
        if day <= self.onset:
            return 0.0
        share = min(1.0, (day - self.onset) / (self.days - self.onset))
        return float(np.expm1(self.shape * share) / np.expm1(self.shape))


def random_life(rng: np.random.Generator) -> Life:
    onset = int(rng.integers(35, 120))
    return Life(
        bearing=str(rng.choice(list(CATALOGUE))),
        rpm=float(rng.choice([740, 980, 1480, 1770, 2950]) * rng.uniform(0.98, 1.0)),
        defect=str(rng.choice(DEFECTS, p=[0.5, 0.35, 0.15])),
        onset=onset,
        days=onset + int(rng.integers(20, 75)),
        unbalance=float(rng.uniform(0.5, 2.4)),
        noise=float(rng.uniform(0.25, 0.7)),
        resonance=float(rng.uniform(2600, 4600)),
        damping=float(rng.uniform(0.02, 0.06)),
        strength=float(rng.uniform(14, 40)),
        shape=float(rng.uniform(1.8, 4.5)),
    )


def measure(life: Life, day: float, rng: np.random.Generator) -> tuple[np.ndarray, float, float]:
    """The signal of one day, the speed it was measured at, and the temperature."""
    rpm = life.rpm * rng.uniform(0.99, 1.01)
    load = rng.uniform(0.8, 1.15)
    time = np.arange(SAMPLES) / RATE
    shaft = rpm / 60
    signal = rng.normal(0, life.noise * load, SAMPLES)
    for harmonic, share in ((1, 1.0), (2, 0.35), (3, 0.15)):
        # Unbalance is given in mm/s, because that is how a machine feels it at any speed.
        signal += (
            life.unbalance
            * 2
            * np.pi
            * harmonic
            * shaft
            / 1000
            * load
            * share
            * np.sin(2 * np.pi * harmonic * shaft * time + rng.uniform(0, 2 * np.pi))
        )
    damage = life.damage(day)
    if damage > 0:
        known = CATALOGUE[life.bearing].frequencies(rpm)
        rate = known[life.defect]
        # Balls slip: the time between two knocks is never quite the same.
        gaps = rng.normal(1 / rate, 0.008 / rate, int(rate * time[-1]) + 3)
        knocks = np.cumsum(gaps) - rng.uniform(0, 1 / rate)
        knocks = knocks[(knocks >= 0) & (knocks < time[-1])]
        # An inner race turns through the loaded side, a ball goes round with the cage, an outer race stays put.
        turning = {"outer": 0.0, "inner": known["shaft"], "ball": known["cage"]}[life.defect]
        heights = (
            life.strength * damage**0.8 * load * (1 + 0.7 * np.cos(2 * np.pi * turning * knocks)) * rng.uniform(0.75, 1.25, len(knocks))
        )
        comb = np.zeros(SAMPLES)
        np.add.at(comb, (knocks * RATE).astype(int), heights)
        ring = np.exp(-life.damping * 2 * np.pi * life.resonance * time[:1024]) * np.sin(2 * np.pi * life.resonance * time[:1024])
        signal += np.convolve(comb, ring)[:SAMPLES]
        # Rough running late in life shakes the whole machine.
        signal += 6.5 * 2 * np.pi * shaft / 1000 * damage**2 * np.sin(2 * np.pi * shaft * time)
    temperature = 42 + 10 * load + 24 * damage**1.5 + rng.normal(0, 1.2)
    return signal, rpm, float(temperature)


def history(life: Life, rng: np.random.Generator, until: int | None = None) -> Iterator[tuple[int, np.ndarray, float, float]]:
    for day in range(min(life.days, until if until is not None else life.days)):
        yield (day, *measure(life, day, rng))
