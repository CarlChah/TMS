# The driver's phone view

A web page a driver opens on their phone. There is nothing to install: it is the same site, at `/driver`, laid out for one hand.

## Getting a driver onto their phone

1. In the dispatch office open **Fleet and drivers**, choose the **Drivers** tab and press **Phone** on the driver's row.
2. Press **Issue a PIN**. You get a six-digit PIN, a link and a QR code. Scan the code with the phone's camera, or send the link. The PIN is shown once; only a scrambled copy is kept.
3. The phone opens signed in. Without the link, the driver types their driver code (such as `D032`) and the PIN at `/driver`.

Issuing a new PIN signs the old phone out. **Remove access** does the same and leaves no PIN. **Preview their screen** shows what the driver sees without a PIN.

The phone must be able to reach the site. On a laptop, `localhost` only works on the laptop itself, so open the TMS through the laptop's network address (for example `http://192.168.1.20:3000`) before issuing the PIN, or use the hosted version.

To keep it on the home screen, use the browser's **Add to Home Screen**. It then opens full screen with its own icon.

## What a driver sees

A driver sees only their own work. Prices, margins, other drivers and other customers never reach the phone.

| Tab | What is on it |
| --- | --- |
| **Trip** | What to do now (drive, wait, load, rest) and why; every stop with its appointment, expected arrival and freight; the next trips; buttons to navigate, confirm a stop, inspect the truck and report a problem. |
| **Map** | The truck and the road ahead on the same map the dispatcher sees. |
| **Hours** | How long the driver may legally drive, with each federal hours-of-service limit explained, and the last eight days on duty. |
| **Messages** | A conversation with the dispatch office. |
| **Me** | Truck, pay for each finished trip, finished trips with their paperwork, and sign out. |

## What a driver does

- **Accept a trip.** Dispatch sees the acknowledgement in the trip's history.
- **Pre-trip inspection.** The walk-round check drivers are required to do before rolling. A defect raises an alert for the office.
- **Confirm a pickup.** Pallet count, the trailer seal number, optional photos.
- **Capture proof of delivery (POD).** The receiver's name, their signature drawn on the screen, the pallet count, optional photos, and anything wrong with the freight: damage, a shortage or extra pieces. A count that differs from the paperwork is flagged automatically. The office sees the signature and photos on the trip, and a freight problem raises an alert. Paperwork can also be added up to 24 hours after leaving a stop.
- **Report a problem.** Running late, held at the dock, a safety concern, or a breakdown. A breakdown stops the truck and gives the dispatcher the usual choices: wait for a repair or send a rescue truck.
- **Navigate.** Opens the phone's maps app with the stop as the destination.

If the phone has no signal, what the driver sends is kept on the phone and sent by itself when coverage returns. Each item carries an id, so a resend is never stored twice.

## Confirming stops by hand

The sample carrier runs on a simulation, which normally closes each stop itself. On the **Me** tab a driver can switch on **Confirm stops myself**. Their truck then stays on the dock at each pickup and delivery until they confirm it on the phone, the way a real driver's app works. If nobody confirms within four hours of network time, the stop closes on its own and the switch turns off, so a forgotten phone cannot strand a truck.

## For developers

- Server: `api/app/driver_api.py`. Driver routes are under `/api/driver/`; the office's side is `/api/fleet/drivers/{id}/phone`, `/phone-access`, `/messages`, `/api/fleet/phones` and `/api/documents/{id}`.
- Tables: `message`, `document`, and four columns on `driver` (`pin_hash`, `pin_set`, `phone_seen`, `hands_on`).
- Engine: `_depart` keeps a proof of delivery the driver captured, and the dwell step holds a truck whose driver confirms by hand (`HOLD_MAX_MIN`).
- Web: `web/app/driver/`, `web/lib/driver.ts`, `web/components/DriverPhone.tsx`. `web/components/Frame.tsx` lists the screens that render without the dispatcher's navigation.
- `api/app/auth.py` and `api/app/tenant.py` are placeholders with the names the accounts work uses; that work replaces them.
- Tests: `api/tests/test_driver.py`.
