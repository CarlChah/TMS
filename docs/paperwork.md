# Paperwork, extra charges and stored files

Freight runs on paper. Every load has a **bill of lading** (the shipper's receipt and the contract for the haul), a signed **proof of delivery**, and often a few receipts for costs nobody planned for. This part of the TMS keeps all of that with the order it belongs to.

## What you can do

| | Carrier staff | The order's customer |
|---|---|---|
| Store files with an order | Yes, and choose whether the customer may see each one | Yes, on its own shipments |
| Open files | Every file of the company | Its own uploads, and files staff shared |
| Paperwork details (BOL, PO, PRO and seal numbers, pieces, who signed, exceptions) | Type them in, or upload a sheet | Read them (not the carrier's notes) |
| Extra charges | Record, approve, withdraw, or upload a sheet | Sees approved charges, with what each one means |
| Claims | Record, approve, deny, mark paid | File one, see the decision |

A public tracking link shows none of this.

## Where it is

- **Orders, then click an order**: the order's panel has *Extra charges*, *Files*, *Paperwork details* and *Claims*.
- **Paperwork** (in the top navigation): charges waiting for approval across all orders, open claims, the latest files, and the spreadsheet upload.
- **Customer portal, a shipment's page**: *Files for this shipment* and *Paperwork and claims*.

## Extra charges

An extra charge (the trade calls it an accessorial) is a cost that comes up after the price was agreed. Kinds and usual rates are in `CHARGE_TYPES` in `api/app/paperwork.py`: detention, layover, lumper fee, driver assist, redelivery, reconsignment, extra stop, reweigh, storage, tolls, liftgate, residential, inside delivery, fuel surcharge adjustment, truck ordered not used, credit, other.

A charge is **pending** until someone approves it. What happens on approval depends on where the order is:

- **Not invoiced yet**: the charge waits and becomes a line on the invoice.
- **Invoiced, not paid**: the line is added to that invoice and the total goes up.
- **Invoiced and paid**: a paid invoice is never changed, so the charge gets an invoice of its own.
- **Cancelled**: the charge (a cancellation fee, say) is invoiced at once.

A charge can be withdrawn unless its invoice is already paid; then the fix is a credit. Detention worked out from dock times is still billed automatically, unless someone entered a detention charge by hand, which replaces it.

## Uploading a sheet

Download the template on the Paperwork screen. It has a `paperwork` sheet and a `charges` sheet; each row names an order number. A `.csv` works too. The file is checked in full and every problem is listed with its sheet, row and column; nothing is saved unless all of it is right. A row identical to a charge already on the order is skipped, so uploading a file twice does not bill twice.

The TMS does not read text out of scans or photos (that needs an OCR or AI service). Files are stored as they are and the details are typed in or uploaded in the sheet.

## Files

Allowed: pdf, png, jpg, gif, webp, heic, tiff, txt, csv, xlsx, docx. The content is checked against the name, so a web page or program renamed to `.pdf` is refused. Limits: 10 MB a file, 40 files an order, 300 MB a company (40 MB for a guest demo); change them with `TMS_MAX_FILE_MB`, `TMS_MAX_FILES_PER_ORDER`, `TMS_MAX_STORAGE_MB`, `TMS_MAX_GUEST_STORAGE_MB`.

Files are kept in the database by default, so there is nothing extra to set up or back up. Set `TMS_FILE_DIR` to keep them in a folder instead. `api/app/storage.py` is the one place to add object storage later.

Restarting the demo, or loading different company data, replaces every order, so the files and charges attached to those orders go with them.

## API

Staff: `GET|PUT /api/orders/{id}/paperwork`, `POST /api/orders/{id}/files` (file as the request body, `?filename=&kind=&customer_visible=`), `GET|PATCH|DELETE /api/files/{id}`, `POST /api/orders/{id}/charges`, `POST /api/charges/{id}/approve|void`, `POST /api/charges/approve-all`, `POST /api/orders/{id}/claims`, `POST /api/claims/{id}/decide`, `GET /api/paperwork/overview|options|template.xlsx`, `POST /api/paperwork/check|upload`.

Customer: `GET /api/portal/shipments/{id}/paperwork`, `POST /api/portal/shipments/{id}/files`, `GET|DELETE /api/portal/files/{id}`, `POST /api/portal/shipments/{id}/claims`.

Tests: `api/tests/test_paperwork.py`. Browser click-through: `node web/e2e/paperwork.js` against a running stack.
