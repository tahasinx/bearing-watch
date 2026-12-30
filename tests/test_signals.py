import numpy as np
import pytest

from bearing_watch.fleet import CATALOGUE, RATE, Life, measure
from bearing_watch.signals import Bearing, diagnose, features, velocity_rms


def life(defect: str, kind: str = "6309") -> Life:
    return Life(kind, 1480, defect, 10, 50, 1.2, 0.4, 3400, 0.035, 24, 2.6)


def test_frequencies_of_a_known_bearing():
    # SKF 6205 at 1797 rpm, the bearing of the Case Western Reserve test rig. Its published factors: 5.4152 and 3.5848 times the speed.
    found = Bearing(9, 7.94, 39.04).frequencies(1797)
    assert found["inner"] / found["shaft"] == pytest.approx(5.4152, abs=0.002)
    assert found["outer"] / found["shaft"] == pytest.approx(3.5848, abs=0.002)
    assert found["ball"] / found["shaft"] == pytest.approx(4.7135, abs=0.005)


def test_velocity_of_a_pure_tone():
    time = np.arange(8192) / RATE
    # 5 mm/s peak at 50 Hz is 5 / √2 mm/s RMS.
    tone = 0.005 * 2 * np.pi * 50 * np.sin(2 * np.pi * 50 * time)
    assert velocity_rms(tone, RATE) == pytest.approx(5 / np.sqrt(2), rel=0.02)


@pytest.mark.parametrize("defect", ["outer", "inner", "ball"])
def test_each_kind_of_damage_is_told_apart(defect, rng):
    bearing = CATALOGUE["6309"]
    sound = features(measure(life(defect), 5, rng)[0], RATE, bearing, 1480)
    assert diagnose(sound) is None
    named = []
    for day in range(38, 46):
        signal, rpm, _ = measure(life(defect), day, rng)
        named.append(diagnose(features(signal, RATE, bearing, rpm)))
    assert named.count(defect) >= 7


def test_a_wrong_bearing_in_the_books_is_not_blamed_with_certainty(rng):
    # Knocking at a frequency that fits none of the parts must not be given a name.
    signal, rpm, _ = measure(life("outer"), 45, rng)
    assert diagnose(features(signal, RATE, Bearing(11, 9.0, 61.0), rpm)) != "outer"


@pytest.mark.parametrize(
    ("signal", "rate"),
    [(np.zeros(8192), RATE), (np.ones(100), RATE), (np.full(8192, np.nan), RATE), (np.random.default_rng(1).normal(size=8192), 2000)],
)
def test_useless_signals_are_refused(signal, rate):
    with pytest.raises(ValueError, match=r"signal|rate"):
        features(signal, rate, CATALOGUE["6309"], 1480)
