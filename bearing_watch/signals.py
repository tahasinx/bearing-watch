"""From a vibration signal to numbers that say something about the bearing.

Acceleration is in m/s², velocity in mm/s, frequencies in Hz.
"""

from dataclasses import dataclass
from math import cos, radians

import numpy as np
from scipy.signal import butter, hilbert, sosfiltfilt

DEFECTS = ("outer", "inner", "ball")
# Impacts of a damaged bearing ring the metal around it at a few kilohertz, far above the shaft and its harmonics.
IMPACT_BAND = (2000.0, 5500.0)


@dataclass(frozen=True)
class Bearing:
    """The geometry decides at which frequency each kind of damage knocks."""

    balls: int
    ball_mm: float
    pitch_mm: float
    angle_deg: float = 0.0

    def __post_init__(self) -> None:
        if not 3 <= self.balls <= 60 or not 0 < self.ball_mm < self.pitch_mm or not 0 <= self.angle_deg < 60:
            raise ValueError("bearing")

    def frequencies(self, rpm: float) -> dict[str, float]:
        shaft = rpm / 60
        ratio = self.ball_mm / self.pitch_mm * cos(radians(self.angle_deg))
        return {
            "shaft": shaft,
            "cage": shaft / 2 * (1 - ratio),
            "outer": self.balls * shaft / 2 * (1 - ratio),
            "inner": self.balls * shaft / 2 * (1 + ratio),
            # A damaged ball touches both races in one turn, so it knocks at twice its own spin.
            "ball": shaft * self.pitch_mm / self.ball_mm * (1 - ratio**2),
        }


def band(signal: np.ndarray, rate: float, low: float, high: float) -> np.ndarray:
    return sosfiltfilt(butter(4, (low, min(high, rate * 0.45)), "bandpass", fs=rate, output="sos"), signal)


def spectrum(signal: np.ndarray, rate: float) -> tuple[np.ndarray, np.ndarray]:
    """Amplitudes of the frequencies in a signal, corrected for the window."""
    window = np.hanning(len(signal))
    amplitude = np.abs(np.fft.rfft((signal - signal.mean()) * window)) * 2 / window.sum()
    return np.fft.rfftfreq(len(signal), 1 / rate), amplitude


def envelope_spectrum(signal: np.ndarray, rate: float) -> tuple[np.ndarray, np.ndarray]:
    """How often the metal rings, instead of how it rings. Damage shows here long before it can be heard."""
    envelope = np.abs(hilbert(band(signal, rate, *IMPACT_BAND)))
    return spectrum(envelope, rate)


def velocity_rms(signal: np.ndarray, rate: float) -> float:
    """Velocity from 10 to 1000 Hz in mm/s, the measure that machine standards use."""
    frequency, amplitude = spectrum(signal, rate)
    inside = (frequency >= 10) & (frequency <= 1000)
    velocity = amplitude[inside] / (2 * np.pi * frequency[inside]) * 1000
    # A Hann window spreads each line over its neighbours; 1.5 is its noise bandwidth.
    return float(np.sqrt((velocity**2).sum() / 2 / 1.5))


def knocking(frequency: np.ndarray, amplitude: np.ndarray, expected: float) -> float:
    """How far the first three harmonics of a defect frequency stand out from what is around them."""
    ratios = []
    for harmonic in (1, 2, 3):
        centre = expected * harmonic
        # Balls slip a little, so the knocking comes up to two percent beside the calculated frequency.
        near = np.abs(frequency - centre) <= max(0.02 * centre, 2 * frequency[1])
        around = (np.abs(frequency - centre) <= 0.35 * expected) & ~near
        if near.any() and around.sum() > 3:
            ratios.append(amplitude[near].max() / (np.median(amplitude[around]) + 1e-12))
    return float(np.mean(ratios)) if ratios else 0.0


def features(signal: np.ndarray, rate: float, bearing: Bearing, rpm: float) -> dict[str, float]:
    signal = np.asarray(signal, dtype=float)
    if len(signal) < 4096 or not np.isfinite(signal).all():
        raise ValueError("signal")
    if rate < 2 * IMPACT_BAND[0] * 1.3 or not 60 <= rpm <= 30_000:
        raise ValueError("rate")
    signal = signal - signal.mean()
    impacts = band(signal, rate, *IMPACT_BAND)
    impact_rms = float(np.sqrt((impacts**2).mean()))
    if impact_rms < 1e-9:
        raise ValueError("signal")
    frequency, amplitude = envelope_spectrum(signal, rate)
    expected = bearing.frequencies(rpm)
    return {
        "velocity": velocity_rms(signal, rate),
        "impacts": impact_rms,
        "kurtosis": float((impacts**4).mean() / (impacts**2).mean() ** 2),
        "crest": float(np.abs(impacts).max() / impact_rms),
        **{f"knock_{kind}": knocking(frequency, amplitude, expected[kind]) for kind in DEFECTS},
    }


def diagnose(measured: dict[str, float], least: float = 6.0) -> str | None:
    """Which part is damaged, or None when nothing knocks clearly enough."""
    kinds = sorted(DEFECTS, key=lambda k: measured[f"knock_{k}"], reverse=True)
    best, second = measured[f"knock_{kinds[0]}"], measured[f"knock_{kinds[1]}"]
    return kinds[0] if best >= least and best >= 1.25 * second else None
