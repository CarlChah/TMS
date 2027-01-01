# GehirnTruckOp TMS

This is a TMS (transportation management system) for a trucking company that owns its trucks. It plans the loads, finds freight for the trip home so trucks don't drive back empty, follows every truck on a live map, and bills the customer once the freight is delivered.

**[Try it live](https://gehirn.cc/tms)** and choose **Try the demo without an account**. It runs on a free server, so if nobody has used it in a while, give it about a minute to wake up.

![Control tower](docs/img/control-tower.png)

It comes with a sample carrier out of Boston with 62 trucks and 70 drivers, so you can play with it right away. You can also load your own company's data.

## What you can do with it

- **Plan the loads.** You choose what matters most, like profit, on-time delivery or emissions, and it builds the plan around driver hours, pickup windows and empty miles.
- **Run the day.** Trucks move live on the map. When there's a storm, a breakdown or a slow dock, it warns you and shows what each way to fix it would cost.
- **Handle LTL.** There are six terminals in the Northeast, with city routes by day and trailers moving between terminals at night.
- **Test a bad week.** Throw in a storm, a diesel spike or a road closure, and see how the optimizer does next to a simple manual rule.
- **Take care of the money.** Invoices, driver pay, extra charges, and your margin by customer and by lane.

Drivers get their own page on their phone, and customers get a portal to track their freight and book loads.

| Dispatch board | LTL network |
|---|---|
| ![Dispatch board](docs/img/dispatch.png) | ![LTL network](docs/img/ltl.png) |

## Run it yourself

```bash
docker compose up --build
```

Then open <http://localhost:3000> and choose **Try the demo without an account**.

## Good to know

The sample carrier and its orders are made up, but the trucks follow real US highways, and you can switch on live weather alerts from the National Weather Service.

If you want to go deeper, [the details are here](docs/details.md): the optimization models, using your own data, accounts, settings and putting it online.
