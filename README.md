# Bearing Watch

Listens to the vibration of a machine, finds a failing bearing, names the damaged part and says how many days are left, as a range and not as a promise. In English and Bangla.

![A machine with its forecast and the rhythm of the knocks](docs/machine.webp)

## What it does

- **Finds the damage.** A pit in the outer race knocks at another rhythm than one in the inner race or in a ball. The size of the bearing and the speed say which rhythm belongs to which part.
- **Says how long.** A model turns the change since the machine's healthy days into a low, a middle and a high number of days.
- **Explains itself.** Every verdict comes with what changed and by how much, the forecast of each past day, and the signal it was made from.
- **Warns once.** One alert each time a machine gets worse. Somebody takes it, and it ends when the machine is good again.
- **Keeps score.** When a bearing is changed, the team records what was found. The app shows how often it was right, wrong or silent.
- **Takes data from anywhere.** An API with keys for sensors, or a CSV file. Urgent alerts can go to [Asset Care](https://github.com/tahasinx) as fault reports.

| How good is it? | On a phone, in Bangla |
|---|---|
| ![](docs/model.webp) | <img src="docs/phone.webp" width="200"> |

## Does it work?

Tested on 50 bearings that took no part in training or calibration:

| | This app | Rule of thumb | Blind guess |
|---|---|---|---|
| Average error over the last 60 days | **7.2 days** | 13.0 days | 14.1 days |
| Average error in the last two weeks | **3.2 days** | | |
| True day inside the range (promised: 80%) | **88.7%** | | |
| Urgent at least 3 days before failure | **50 of 50** | | |
| False alarms in 900 days of sound bearings | **0** | | |

The rule of thumb is a straight line through the last two weeks, on a logarithmic scale, up to the level at which bearings usually fail.

**Read this before you trust the table: the bearings are simulated.** Nobody hands out two hundred bearings run to failure, so `fleet.py` builds the signals the way damage makes them: impacts that make the metal ring, balls that slip, load that turns with the shaft, noise, imbalance. What it leaves out: other machines nearby, changing speed within a measurement, gears, lubrication faults, bad sensor mounting, and sudden fracture. On real machines expect worse figures. That is why the app counts its own hits and misses, and why no forecast should be used where somebody could get hurt.

One figure does not come from the simulation: the defect frequencies are checked in the tests against the published factors of the SKF 6205 on the Case Western Reserve test rig.

## How it works

1. **Signal** (`signals.py`). Band-pass from 2 to 5.5 kHz, where metal rings. The Hilbert envelope shows how often it rings, and its spectrum is compared with the frequencies of each part. Velocity from 10 to 1000 Hz is integrated in the frequency domain.
2. **Trends** (`model.py`). Eleven figures, all relative to the first ten measurements of the same bearing, so the model carries over between machines.
3. **Forecast.** Three gradient boosting models for the 10, 50 and 90% quantiles. Conformal calibration on 40 other bearings sets the width of the range.
4. **Split by bearing, never by day.** Tomorrow looks like today, so mixing days would let the model copy the answer. A test checks this.

The training data is in the repository and the model is fitted in a few seconds at start, so there is no pickled file to trust. Make everything again with:

```
python -m bearing_watch.model --simulate
```

## Try it

With [Docker](https://www.docker.com/products/docker-desktop/):

```
git clone https://github.com/tahasinx/bearing-watch
cd bearing-watch
docker compose up --build
```

Open http://localhost:8000 and choose a role on the sign-in page. The first start takes about a minute, because the demo plant is measured 684 times.

Without Docker, with Python 3.12 or newer and Node 22:

```
pip install -e .
cd web
npm install
npm run build
cd ..
uvicorn --factory bearing_watch.app:create_app
```

For your own plant set `DEMO=false`, `ADMIN_EMAIL` and `ADMIN_PASSWORD`. Without `DATABASE_URL` the data goes to a SQLite file in `data`.

## Send a measurement

```
curl http://localhost:8000/api/v1/machines/FAN-03/readings \
  -H "Authorization: Bearer bw_..." -H "Content-Type: application/json" \
  -d '{"samples": [0.12, -0.31, ...], "rate": 12800, "rpm": 980, "temperature": 51.5}'
```

At least 4096 samples of acceleration in m/s², at 5200 or more per second. The answer holds the state, the damaged part and the days left. All of the API is described at `/api/docs`.

## Tests

```
pip install -e ".[dev]"
pytest
cd web && npm test && npx playwright install chromium && npm run e2e
```

GitHub Actions runs them on every push, the API on SQLite and on PostgreSQL, and starts the Docker setup.

## Licence

Copyright (c) 2026 Tahasin Islam. All rights reserved. You may read and run this code to evaluate it. See [LICENSE](LICENSE).
