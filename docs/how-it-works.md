# How a trucking company works, in plain words

## Two products

**Full truckload (FTL).** One customer buys the whole trailer. The truck goes to the shipper,
loads, drives straight to the receiver and unloads. Price is mostly miles times a rate per mile.

**Less than truckload (LTL).** A customer ships a few pallets. The carrier collects many small
shipments with city trucks during the day, sorts them at a terminal, moves full trailers between
terminals overnight (linehaul), and delivers with city trucks the next morning. Price depends on
weight, distance and freight class (how dense and awkward the goods are).

## Why the trip home matters

A truck earns only when it is loaded. If a Boston truck delivers in Chicago and drives home empty,
half of its miles earn nothing: fuel, driver pay and wear with no revenue. A paying load for the trip
home is a **backhaul**. Finding good backhauls, sometimes through a third city, is the single largest
lever on a truckload carrier's profit, and it is what the planner's chaining model does.

When no contract customer has a load near the truck, carriers look at a **load board**: a marketplace
of one-off **spot** loads at the going rate of the day. Spot freight pays less, but it beats empty miles.

When every truck is busy, a contract load is not simply lost. Two hours before its pickup window closes it is offered to a
**partner carrier**. The partner quotes a price that follows the market: usually a little under what the customer pays,
sometimes over it. If the price is no more than 6% above the customer's rate, the load is **brokered**: the partner hauls
it, we invoice the customer, and the difference is the brokerage margin. Otherwise the load is turned down.

## The rules

**Hours of service.** US drivers may drive 11 hours inside a 14-hour working day, must take a
30-minute break after 8 hours of driving, and then rest for 10 hours. They may work 70 hours in
8 days; 34 hours off resets that count. A 1,000-mile trip therefore takes about a day and a half,
not 18 hours.

**Appointments.** Shippers and receivers give time windows. Early means waiting, late means a
service failure. Long waits at a dock are billed as **detention**.

**Equipment.** Refrigerated freight needs a refrigerated trailer (a reefer). A trailer carries about
44,000 lb or 26 pallets, whichever limit is reached first.

## The numbers carriers watch

| Number | Meaning | Good looks like |
| --- | --- | --- |
| Empty miles (deadhead) | Share of miles with no freight | Under 15% for truckload |
| On-time delivery | Share of deliveries inside the promised window | Above 95% |
| Revenue per mile | Revenue over all miles, loaded and empty | Depends on the market |
| Operating ratio | Cost as a share of revenue | Under 95% |
| Utilisation | Share of a truck's hours spent working | As high as driver hours allow |
| CO2 per ton-mile | Emissions for moving one ton one mile | Lower is better |

## What the software does with all that

1. **Rates** every order line by line, so a quote can be explained.
2. **Plans** which truck hauls which loads in what order, under the goal you choose.
3. **Runs** the plan on the road, minute by minute, with driver clocks and traffic.
4. **Watches** every arrival time and raises an alert, with options, when a promise is at risk.
5. **Bills** the customer on delivery and settles the driver's pay per trip.
6. **Reports** service, margin, emissions and what the backhauls saved.

## Real weather

Everything above runs on invented signals. One feed is real: weather alerts from the National Weather Service (`api.weather.gov`, free, no key). It is off by default so the sample run stays repeatable. Switch on **Real weather** under **Run settings** in the top bar, or set `real_weather` to true with `PATCH /api/sim/settings`. The switch then says what it is doing: how many real alerts are applied, or that the weather service could not be reached. The online site needs nothing more. On your own machine the API must be able to reach `api.weather.gov`.

**What it does.** Every five minutes a background thread asks the weather service which alerts are in effect in the lower 48 states. It keeps the kinds that slow a truck (winter storm, ice, snow squall, dense fog, high wind, flash flood, severe thunderstorm and so on) and ignores the rest (marine, heat, air quality, watches for weather that has not started). Each kept alert becomes a weather signal with the alert's true outline: either the polygon the forecaster drew, or the outlines of the forecast zones the alert names, which are fetched once and kept on disk. A truck inside the outline drives at a fraction of normal speed. From there it is the same machinery as a simulated storm: arrival times move, loads go at risk, alerts open and the autopilot or the dispatcher reacts.

**How much slower.** The table is in `api/app/sim/weather.py` (`EFFECTS`), from 35% of normal speed in a blizzard warning to 92% in a wind advisory. These numbers are this project's working assumptions, not weather service figures. `GET /api/weather` lists them.

**Two clocks.** Alerts are about the real world today. The sample carrier lives on a simulated clock that starts on Monday 11 January 2027 and can run up to 3,600 times faster than real time. The rule that joins them:

> A real alert starts on the run's clock at the moment it is picked up, and lasts as long as it has left in the real world.

A warning with six real hours left slows trucks for six hours of the run, whether the clock is at 1x or 1,800x. An alert due to start two hours from now starts two hours into the run. If the weather service extends, shortens or cancels an alert, the signal moves by the same amount. Once an alert has run out on the run's clock it is not applied again, even though it may still be in effect outside your window, because a fast clock would otherwise sit inside the same storm for the whole two weeks. **Apply today's weather again** on the control tower starts every alert in effect afresh. At 1x speed the two clocks tick together and none of this matters.

**How to tell real from simulated.** Real alerts are solid blue outlines in their true shape on the map; simulated weather is a grey dashed circle. In the signal list each entry carries a chip: Real, Simulated (invented by the simulator) or Injected (you pressed a button). A real alert also shows when it ends in the real world, in your own time zone, and which forecast office issued it. The event feed marks them "Real weather alert".

**When the weather service cannot be reached** the panel says so, the run carries on with whatever signals it has, and the next check tries again.

Settings, all optional: `TMS_NWS_STATES` (comma-separated states to watch), `TMS_NWS_REFRESH_S` (seconds between checks, default 300), `TMS_NWS_USER_AGENT` (how the client names itself to the service; the default names the software only), `TMS_CACHE_DIR` (where zone outlines are kept).
