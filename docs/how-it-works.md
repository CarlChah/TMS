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
