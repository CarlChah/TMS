# The customer portal

A shipper (the carrier's customer) gets its own small site inside the TMS. It is built for a phone first.

| Page | What the customer does there |
| --- | --- |
| `/portal` | Sees its shipments in progress, delivered and cancelled, with its on-time record, open invoices and CO2. |
| `/portal/shipments/<id>` | Follows one shipment: a live map with the truck and the road ahead, an estimated delivery time, each step from booking to signature, the price, and printable paperwork. |
| `/portal/quote` | Asks for a price. Every way the carrier can move the freight is priced at once (full truckload or shared truck, standard or expedited where that is actually faster), with a delivery promise and a CO2 estimate. The prices are held for 48 hours and can be booked in one tap. |
| `/portal/invoices` | Open balance, what is past due, and each invoice as a printable sheet. |
| `/track/<code>` | A public page for one shipment, for whoever is waiting for the freight. No sign-in, no prices, no paperwork. |

The carrier's staff manage it on the **Customers** screen: open the portal as any customer, copy a customer's access link, turn links off, and see the prices customers asked for. Any order's drawer has **Copy tracking link**.

## Freight terms used here

- **Bill of lading (BOL)**: the receipt and contract for the freight. The shipper hands it to the driver at pickup and the receiver signs it.
- **Proof of delivery (POD)**: the signed record that the receiver got the freight.
- **Freight class**: a number from 50 to 500 that prices shared-truck (LTL) freight by how dense and easy to handle it is.
- **Accessorial**: an extra charge beyond the haul, such as a liftgate where there is no loading dock.

## How one customer is kept from seeing another's freight

- Every `/api/portal/*` route needs a key in `Authorization: Bearer <key>`. The key decides the customer; nothing in the request can name a different one.
- Every query in `api/app/portal.py` is narrowed to that customer. Asking for another customer's shipment, quote or invoice answers exactly as if it did not exist (404).
- What a customer is sent is built field by field in `portal.py`, never from the staff serializers, so the carrier's cost, margin, internal notes, the reason a load ran late, what a partner carrier charged and other customers' stops are not in it. A shared-truck route shows "2 stops before yours", never whose stops.
- Keys and tracking codes are random and stored only as SHA-256 hashes. A link can be turned off.
- `api/tests/test_portal.py` checks all of this.

## What is a placeholder

`api/app/auth.py` and `api/app/tenant.py` are small stand-ins with the function names agreed with the accounts work, which replaces them with real sign-in (users, roles, many companies). Until that lands, the staff screens and `/api/portal-admin/*` have no sign-in of their own, as in v1, so do not put this version on the public internet by itself.

No email or text message is sent: there is no mail provider yet, so links are copied and sent by hand.

## Try it

1. Start the stack and open **Customers**.
2. Press **Open portal** beside a customer with shipments in progress.
3. Press Run on the staff screen's clock and watch the truck move on the customer's shipment page.
4. On **Get a price**, price a shipment and book it. It appears on the staff **Orders** screen at once, marked as booked by the customer, and the planner picks it up.

`node web/e2e/portal.js` clicks through all of it at desktop and phone width against a running stack.
