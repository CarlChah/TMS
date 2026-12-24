# Arrival times that learn

An **ETA** (estimated time of arrival) is the time the system says a truck will reach a stop. It is shown in the control tower, on trips, in late-risk alerts, on the driver's phone and on the customer's tracking page. This page explains how the system improves that time from the carrier's own past trips, how sure it is, and how much better it measured.

## Two estimates

**The plain estimate** is arithmetic. Miles left on the current leg at the speed live traffic and weather allow, then each later leg at the planning speed, plus the planned dock time at every stop and any rest the driver must legally take on the way.

**The learned estimate** runs the same arithmetic with three figures corrected from history:

| What is learned | From what record | How |
| --- | --- | --- |
| Driving time for a leg | Planned minutes against the minutes the driver's logging device counted, for every finished leg | The ratio of the two, by kind of trip and by leg length (under 5 miles, 5 to 15, 15 to 50, 50 to 150, 150 to 400, over 400) |
| Time at a stop | Planned dock time against arrival-to-departure time | The ratio, by kind of trip and kind of stop, then a second ratio for each dock |
| Waiting for an appointment | How long trucks that arrived early really stayed | The share of the early time spent waiting, by how early the truck was |

Each ratio is "total actual over total planned", pulled toward 1 as if about ten ordinary trips that matched the plan had already been seen. Two odd trips barely move it and four hundred move it fully. One freak leg counts for at most three times its plan. A kind or length of leg never seen stays at the plain estimate.

## The likely range

Every arrival time the system shows is saved before the truck arrives, once for each look-ahead band (under 30 minutes, 30 to 60, 1 to 2 hours, 2 to 4, 4 to 8, 8 to 16, over 16). When the truck arrives, each saved forecast is marked with the real time. The range shown next to an ETA is the band that held 8 in 10 of the past misses for that kind of trip and that look-ahead: "ETA 14:20, likely 14:05 to 14:50". Statisticians call this a split-conformal interval. It makes no assumption about the shape of the errors, which matters here because they are lopsided: trucks are late by more than they are early.

One more rule widens it. A driver close to a legal driving limit may or may not need a ten-hour rest before the stop. The forecast is rerun with 5% less and 5% more driving, and if either moves the arrival by more than two hours the range is stretched to hold that outcome.

A range needs at least 30 marked forecasts for its band. Until then none is shown.

## What it may not see

The trips are simulated, so the learner could cheat by reading the simulator's settings. It does not. `api/app/eta.py` imports nothing from the simulator, and the history table holds only what a real carrier records: where and when a truck left and arrived, miles, driving minutes, the planned figures and the time spent at the stop. A test checks both. While checking this, one place was found where the old estimate did see the future: for a truck already on a dock it used the true time left there. With learning on, both estimates now use the planned dock time less the time already spent.

A new company starts with no history: the learned estimate equals the plain one and no range is shown. History belongs to one company and is cleared when its data is restarted or replaced, because a restart replays the same days.

## How much better, measured

`python api/scripts/eta_study.py` runs the sample carrier for four weeks from an empty history. Every figure below is a forecast stored before the truck arrived, so each one is a test on a trip the learner had not seen. "Miss" is the gap between forecast and real arrival, early or late.

Sample carrier, seed 7, four weeks (14,250 forecasts; a second carrier, seed 11, is in brackets):

| | Plain | Learned |
| --- | --- | --- |
| Average miss, all trips | 22.9 min (22.0) | 14.0 min (13.9) |
| Average miss in weeks 3 and 4 | 22.7 min (18.8) | 13.2 min (11.1) |
| Within 15 minutes | 75% (77%) | 81% (82%) |
| Misses over two hours | 561 (524) | 168 (134) |
| Arrivals inside the likely range (aim: 80%) | | 82% (83%) |

By kind of trip, seed 7:

| Trip | Forecasts | Plain miss | Learned miss |
| --- | --- | --- | --- |
| Local pickup and delivery | 9,695 | 25.2 min | 12.1 min |
| Truckload | 2,718 | 26.2 min | 26.0 min |
| Linehaul (terminal to terminal) | 1,622 | 4.4 min | 4.4 min |
| Empty repositioning | 215 | 16.7 min | 16.7 min |

On the national sample network (198 tractors, two weeks, 14,674 forecasts) the average miss fell from 20.2 to 13.4 minutes: local routes from 24.4 to 12.3, and truckloads from 18.1 to 15.9, the one place truckloads improved, because trucks there drive more mid-length legs where the planning speed is off.

By look-ahead, seed 7, weeks 3 and 4: under an hour there is no difference (2 to 4 minutes either way). At 2 to 4 hours the miss falls from 26 to 15 minutes, at 4 to 8 hours from 65 to 23, at 8 to 16 hours from 79 to 36. Beyond 16 hours neither is good (about 145 minutes).

**What this says, plainly.**

- Nearly all of the gain is on local routes, and most of that is one lesson: a local truck that reaches a stop more than about 45 minutes early waits for the appointment, which the plain estimate did not allow for, so every later stop on the route was forecast too early. The rest is smaller: dock time runs about 5% over plan and mid-length local legs about 6% over.
- Truckload and linehaul forecasts did not improve. Their typical miss is already about one minute, because the plain estimate follows live traffic. What is left are surprises no history predicts: breakdowns, crashes, and a rest stop that tips one way or the other.
- Time of day and area were tried as extra factors and gave no measurable gain in this simulated world, so they were left out rather than kept for show. On real data, with real rush hours and slow docks, they would be the first thing to add back.
- The range held 82% to 83% of arrivals against an aim of 80%.

## Using it

![The arrival-time scoreboard on the Service page](img/arrival-times.png)

**Service → How good are the arrival times?** shows the live scoreboard for the company: finished legs learned from, both misses, the share inside the range, the breakdown by look-ahead and trip kind, and what has been learned in plain sentences. The switch there turns learning off, which puts every screen back on the plain estimate and stops recording. `GET /api/eta` returns the same figures.

The what-if lab runs with learning off, so its comparisons are unchanged.

## Not done

- Forecasts beyond 16 hours are poor in both methods. One cause is known: the forecast does not let hours worked eight days ago drop out of the 70-hour count as the days pass, so it sometimes expects a 34-hour reset that never comes.
- Trips that have not started show their planned times, not a learned estimate.
- A dock known to be backed up right now does not yet delay the forecast for trucks still on their way to it.
