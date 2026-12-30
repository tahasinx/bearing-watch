import json

import numpy as np

from bearing_watch import model as m
from bearing_watch.fleet import CATALOGUE, RATE, Life, history
from bearing_watch.signals import features


def readings(life: Life, rng, until: int) -> list[m.Reading]:
    return [m.Reading(day, *features(s, RATE, CATALOGUE[life.bearing], rpm).values(), t) for day, s, rpm, t in history(life, rng, until)]


def test_no_bearing_is_in_two_parts_of_the_data():
    with np.load(m.FLEET) as stored:
        parts = m.split(stored["rows"], stored["defect"])
    groups = [set(np.unique(p[0][:, 0])) for p in parts]
    assert not groups[0] & groups[1] and not groups[1] & groups[2] and not groups[0] & groups[2]
    assert sum(map(len, groups)) == 200


def test_the_published_figures_are_what_the_code_gives(model):
    """The report is made by the same code. If either changes, this fails until the report is made again."""
    told = json.loads(m.REPORT.read_text())
    with np.load(m.FLEET) as stored:
        _, _, (test, _) = m.split(stored["rows"], stored["defect"])
    X, y, _ = m.examples(test)
    found = model.predict(X)
    close = y < m.HORIZON
    assert abs(np.abs(found[close, 1] - y[close]).mean() - told["error"]) < 0.3
    assert abs(((y >= found[:, 0]) & (y <= found[:, 2])).mean() - told["covered"]) < 0.02
    # The range keeps its word, and the model beats the rule of thumb and a blind guess.
    assert told["covered"] >= told["wanted"]
    assert told["error"] < 0.7 * told["error_rule"] and told["error"] < 0.7 * told["error_guess"]


def test_a_machine_goes_from_good_to_act_before_it_fails(model, rng):
    life = Life("6208", 1480, "outer", 40, 80, 1.0, 0.4, 3300, 0.04, 26, 2.5)
    days = readings(life, rng, 80)
    verdicts = [""]
    for n in range(80):
        verdicts.append(m.state(days[: n + 1], model.forecast(days[: n + 1]), 4.5, 7.1, verdicts[-1]))
    verdicts = verdicts[1:]
    assert set(verdicts[:10]) == {"new"} and set(verdicts[12:40]) == {"good"}
    first = verdicts.index("act")
    assert 45 < first <= 77
    # Once it is urgent it stays urgent.
    assert set(verdicts[first:]) == {"act"}


def test_a_young_machine_gets_no_forecast(model, rng):
    days = readings(Life("6208", 1480, "outer", 40, 80, 1.0, 0.4, 3300, 0.04, 26, 2.5), rng, m.BASELINE)
    assert model.forecast(days) is None
    assert m.state(days, None, 4.5, 7.1) == "new"
    assert m.state(days, None, 0.01, 7.1) == "watch"
