"""Files, paperwork details, extra charges and claims kept with an order."""
import io

import pytest

from tests.conftest import sign_in

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def step(client, minutes):
    r = client.post("/api/sim/step", json={"minutes": minutes})
    assert r.status_code == 200, r.text


def orders(client, status):
    return client.get(f"/api/orders?status={status}&limit=1000").json()["orders"]


def put_file(client, oid, name, data, headers=None, portal=False, **params):
    path = f"/api/portal/shipments/{oid}/files" if portal else f"/api/orders/{oid}/files"
    return client.post(path, params={"filename": name, **params}, content=data, headers=headers or {})


def link(client, customer_id):
    r = client.post("/api/portal-admin/links", json={"customer_id": customer_id})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["key"]}


def test_files_are_stored_with_an_order_and_checked_on_the_way_in(client):
    o = orders(client, "booked")[0]
    r = put_file(client, o["id"], "signed bol.pdf", PDF, kind="bol", note="driver copy")
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["kind_label"] == "Bill of lading" and f["size"] == len(PDF) and f["customer_visible"] is False
    got = client.get(f"/api/files/{f['id']}")
    assert got.status_code == 200 and got.content == PDF
    assert got.headers["content-type"] == "application/pdf" and "attachment" in got.headers["content-disposition"]
    assert got.headers["x-content-type-options"] == "nosniff"
    b = client.get(f"/api/orders/{o['id']}/paperwork").json()
    assert [x["filename"] for x in b["files"]] == ["signed bol.pdf"]
    assert any(h["kind"] == "file_added" for h in client.get(f"/api/orders/{o['id']}").json()["history"])
    # the same file twice, a web page, a program renamed to .pdf, an empty file and a path in the name
    assert put_file(client, o["id"], "again.pdf", PDF).status_code == 409
    assert put_file(client, o["id"], "page.html", b"<script>alert(1)</script>").status_code == 415
    assert put_file(client, o["id"], "page.svg", b"<svg/>").status_code == 415
    assert put_file(client, o["id"], "fake.pdf", b"MZ\x90\x00 not a pdf").status_code == 415
    assert put_file(client, o["id"], "empty.png", b"").status_code == 400
    assert put_file(client, o["id"], "x.pdf", PDF, kind="nonsense").status_code == 400
    assert put_file(client, 99999999, "x.pdf", PDF).status_code == 404
    r = put_file(client, o["id"], "../../etc/dock photo.png", PNG, kind="photo")
    assert r.status_code == 200 and r.json()["filename"] == "dock photo.png"
    # too big is refused
    from app import paperwork
    big = b"%PDF-1.4\n" + b"0" * (paperwork.MAX_FILE_BYTES + 10)
    assert put_file(client, o["id"], "big.pdf", big).status_code == 413
    # edit and delete
    assert client.patch(f"/api/files/{f['id']}", json={"kind": "pod", "customer_visible": True}).json()["customer_visible"] is True
    assert client.delete(f"/api/files/{f['id']}").status_code == 200
    assert client.get(f"/api/files/{f['id']}").status_code == 404
    assert len(client.get(f"/api/orders/{o['id']}/paperwork").json()["files"]) == 1
    u = client.get("/api/paperwork/options").json()["usage"]
    assert u["files"] == 1 and u["used_bytes"] == len(PNG)


def test_a_customer_sees_only_shared_files_on_its_own_orders(client, anon):
    cs = [c for c in client.get("/api/portal-admin/customers").json() if c["active"] >= 2]
    a, b = cs[0], cs[1]
    ha, hb = link(client, a["id"]), link(client, b["id"])
    oa = client.get("/api/portal/shipments?show=all&limit=50", headers=ha).json()["shipments"][0]["id"]
    ob = client.get("/api/portal/shipments?show=all&limit=50", headers=hb).json()["shipments"][0]["id"]
    hidden = put_file(client, oa, "internal cost sheet.pdf", PDF, kind="other").json()
    shared = put_file(client, oa, "signed pod.pdf", PDF + b"%pod", kind="pod", customer_visible="1").json()
    theirs = put_file(client, ob, "their pod.pdf", PDF + b"%b", kind="pod", customer_visible="1").json()
    staff_token = client.headers.pop("Authorization")  # from here the browser carries only the customer's key
    seen = client.get(f"/api/portal/shipments/{oa}/paperwork", headers=ha).json()
    assert [f["filename"] for f in seen["files"]] == ["signed pod.pdf"]
    assert "customer_visible" not in seen["files"][0] and seen["files"][0]["uploaded_by"] == "The carrier"
    assert client.get(f"/api/portal/files/{shared['id']}", headers=ha).content == PDF + b"%pod"
    assert client.get(f"/api/portal/files/{hidden['id']}", headers=ha).status_code == 404
    assert client.get(f"/api/portal/files/{theirs['id']}", headers=ha).status_code == 404
    assert client.get(f"/api/portal/shipments/{ob}/paperwork", headers=ha).status_code == 404
    assert put_file(client, ob, "sneak.pdf", PDF + b"%s", headers=ha, portal=True).status_code == 404
    assert client.delete(f"/api/portal/files/{shared['id']}", headers=ha).status_code == 403
    # staff routes are closed to a customer, and nothing opens without signing in
    for path in (f"/api/files/{shared['id']}", f"/api/orders/{oa}/paperwork", "/api/paperwork/overview", "/api/charges"):
        assert client.get(path, headers=ha).status_code == 403, path
        assert client.get(path).status_code == 401, path
    assert put_file(client, oa, "x.pdf", PDF, headers=ha).status_code == 403
    assert client.get(f"/api/portal/files/{shared['id']}").status_code == 401
    # the customer adds its own file: it and the carrier see it, the other customer does not
    r = put_file(client, oa, "packing list.csv", b"pallet,cartons\n1,40\n2,38\n", headers=ha, portal=True, kind="packing_list")
    assert r.status_code == 200, r.text
    mine = r.json()
    assert mine["mine"] and mine["can_delete"]
    # an identical copy of a file the customer cannot see is taken without saying one exists
    assert put_file(client, oa, "copy.pdf", PDF, headers=ha, portal=True).status_code == 200
    assert client.get(f"/api/portal/files/{mine['id']}", headers=hb).status_code == 404
    assert put_file(client, oa, "bad.html", b"<html>", headers=ha, portal=True).status_code == 415
    client.headers["Authorization"] = staff_token
    staff_view = client.get(f"/api/orders/{oa}/paperwork").json()["files"]
    row = next(f for f in staff_view if f["id"] == mine["id"])
    assert row["uploaded_role"] == "customer" and row["customer_visible"] is True
    assert client.patch(f"/api/files/{mine['id']}", json={"customer_visible": False}).status_code == 400
    assert client.delete(f"/api/portal/files/{mine['id']}", headers=ha).status_code == 200
    # a public tracking link shows no documents
    code = client.post("/api/portal-admin/track-links", json={"order_id": oa}).json()["path"].rsplit("/", 1)[1]
    pub = client.get(f"/api/public/track/{code}", headers={"Authorization": ""}).json()
    assert "files" not in pub and "lines" not in pub
    # another company cannot reach the file at all
    other = anon.__class__(anon.app)
    sign_in(other, other.post("/api/auth/guest").json())
    assert other.get(f"/api/files/{shared['id']}").status_code == 404
    assert other.get(f"/api/orders/{oa}/paperwork").status_code == 404
    assert put_file(other, oa, "x.pdf", PDF + b"%o").status_code == 404


def test_paperwork_details_are_typed_in_and_checked(client):
    o = orders(client, "booked")[0]
    r = client.put(f"/api/orders/{o['id']}/paperwork", json={"bol_number": " BOL-1 ", "pieces_shipped": "22", "pieces_received": 21, "received_at": "2027-01-12 14:30",
                                                              "received_by": "M. Alvarez", "exceptions": "1 pallet crushed"})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["bol_number"] == "BOL-1" and d["pieces_shipped"] == 22 and d["received_at"] == "2027-01-12T14:30:00"
    assert client.put(f"/api/orders/{o['id']}/paperwork", json={"seal_number": "S9", "exceptions": ""}).json()["data"].keys() == {
        "bol_number", "pieces_shipped", "pieces_received", "received_at", "received_by", "seal_number"}
    assert client.put(f"/api/orders/{o['id']}/paperwork", json={"pieces_shipped": "many"}).status_code == 400
    assert client.put(f"/api/orders/{o['id']}/paperwork", json={"made_up": 1}).status_code == 400
    assert client.put(f"/api/orders/{o['id']}/paperwork", json={"received_at": "yesterday"}).status_code == 400
    kinds = [h["kind"] for h in client.get(f"/api/orders/{o['id']}").json()["history"]]
    assert "paperwork_updated" in kinds and "paperwork_short" in kinds


def test_extra_charges_reach_the_invoice(client):
    step(client, 60 * 34)
    delivered = orders(client, "delivered")
    invoiced = orders(client, "invoiced")
    assert delivered and invoiced, "the sample carrier should have delivered and invoiced freight after 34 hours"
    # 1. approved before the invoice: it is a line on the invoice; a pending one is not
    o = delivered[0]
    base = o["rate"]["total"]
    r = client.post(f"/api/orders/{o['id']}/charges", json={"code": "lumper", "amount": 185, "note": "receipt 20417", "approve": True})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved" and "when the order is billed" in r.json()["result"]
    wait = client.post(f"/api/orders/{o['id']}/charges", json={"code": "redelivery"}).json()
    assert wait["status"] == "pending" and wait["amount"] == 150.0
    det = client.post(f"/api/orders/{o['id']}/charges", json={"code": "detention", "quantity": 2.5, "approve": True}).json()
    assert det["amount"] == 187.5 and det["label"] == "Detention, 2.5 h at $75.00"
    inv = client.post(f"/api/orders/{o['id']}/invoice").json()
    full = client.get(f"/api/orders/{o['id']}").json()
    labels = [l["label"] for l in full["invoice"]["lines"]]
    assert "Lumper fee" in labels and "Redelivery" not in labels
    assert sum(1 for l in full["invoice"]["lines"] if l["code"] == "detention") == 1  # the hand-entered detention replaces the worked-out one
    assert inv["total"] == pytest.approx(base + 185 + 187.5, abs=0.02) and full["revenue"] == inv["total"]
    b = client.get(f"/api/orders/{o['id']}/paperwork").json()
    assert {c["code"]: c["status"] for c in b["charges"]} == {"lumper": "invoiced", "redelivery": "pending", "detention": "invoiced"}
    # 2. approved after the invoice, while unpaid: added to the same invoice
    r = client.post(f"/api/charges/{wait['id']}/approve").json()
    assert r["status"] == "invoiced" and inv["number"] in r["result"]
    full = client.get(f"/api/orders/{o['id']}").json()
    assert full["invoice"]["total"] == pytest.approx(inv["total"] + 150, abs=0.02) and full["revenue"] == full["invoice"]["total"]
    assert client.post(f"/api/charges/{wait['id']}/approve").status_code == 400
    # 3. withdrawn: it comes off again
    assert client.post(f"/api/charges/{wait['id']}/void", json={"reason": "receiver was open"}).json()["status"] == "void"
    full = client.get(f"/api/orders/{o['id']}").json()
    assert full["invoice"]["total"] == pytest.approx(inv["total"], abs=0.02) and full["revenue"] == full["invoice"]["total"]
    # 4. a paid invoice is never changed: the charge gets its own invoice and cannot be withdrawn
    invs = client.get("/api/invoices?limit=1000").json()
    mine = next(i for i in invs if i["order_id"] == o["id"])
    assert client.post(f"/api/invoices/{mine['id']}/pay").status_code == 200
    late = client.post(f"/api/orders/{o['id']}/charges", json={"code": "storage", "quantity": 2, "approve": True}).json()
    assert late["status"] == "invoiced" and "new invoice" in late["result"] and late["amount"] == 100.0
    b = client.get(f"/api/orders/{o['id']}/paperwork").json()
    assert len(b["invoices"]) == 2 and b["invoices"][0]["total"] == pytest.approx(inv["total"], abs=0.02) and b["invoices"][1]["total"] == 100.0
    assert client.post(f"/api/charges/{late['id']}/void").status_code == 200  # its own invoice is unpaid, so it can still go
    assert len(client.get(f"/api/orders/{o['id']}/paperwork").json()["invoices"]) == 1
    paid_line = next(c for c in b["charges"] if c["code"] == "lumper")
    assert client.post(f"/api/charges/{paid_line['id']}/void").status_code == 400
    # 5. a credit takes money off; bad input is refused with a reason
    o2 = invoiced[0]
    before = client.get(f"/api/orders/{o2['id']}").json()["invoice"]["total"]
    cr = client.post(f"/api/orders/{o2['id']}/charges", json={"code": "credit", "amount": 50, "note": "late delivery goodwill", "approve": True}).json()
    assert cr["amount"] == -50.0
    assert client.get(f"/api/orders/{o2['id']}").json()["invoice"]["total"] == pytest.approx(before - 50, abs=0.02)
    for body in ({"code": "nope", "amount": 5}, {"code": "lumper"}, {"code": "lumper", "amount": -5}, {"code": "detention"}, {"code": "other", "amount": 5},
                 {"code": "lumper", "amount": "lots"}, {"code": "lumper", "amount": 1e9}, {"code": "credit", "amount": 1e6, "note": "x"}, {"code": "layover", "quantity": 0}):
        r = client.post(f"/api/orders/{o2['id']}/charges", json=body)
        assert r.status_code == 400 and len(r.json()["detail"]) > 10, body
    # 6. a cancelled order is billed its fee at once
    oc = orders(client, "booked")[0]
    assert client.post(f"/api/orders/{oc['id']}/cancel", json={}).status_code == 200
    t = client.post(f"/api/orders/{oc['id']}/charges", json={"code": "tonu", "approve": True}).json()
    assert t["status"] == "invoiced" and t["amount"] == 250.0
    # 7. the list of what is waiting, and approve everything
    client.post(f"/api/orders/{o2['id']}/charges", json={"code": "liftgate"})
    ov = client.get("/api/paperwork/overview").json()
    assert ov["totals"]["pending_count"] == 1 and ov["pending"][0]["order"] == o2["number"] and ov["pending"][0]["customer"]
    assert client.post("/api/charges/approve-all").json() == {"approved": 1, "total": 85.0}
    assert client.get("/api/paperwork/overview").json()["totals"]["pending_count"] == 0
    # the customer sees approved charges on its shipment, with what they mean
    h = link(client, o2["customer_id"])
    seen = client.get(f"/api/portal/shipments/{o2['id']}/paperwork", headers=h).json()
    assert {c["label"] for c in seen["charges"]} >= {"Liftgate"} and all(c["help"] for c in seen["charges"])
    ship = client.get(f"/api/portal/shipments/{o2['id']}", headers=h).json()
    assert any(l["label"] == "Liftgate" for l in ship["invoice"]["lines"]) and all("charge_id" not in l for l in ship["invoice"]["lines"])


def test_the_spreadsheet_upload_checks_everything_before_saving(client):
    import openpyxl

    step(client, 60 * 30)
    t = client.get("/api/paperwork/template.xlsx")
    assert t.status_code == 200 and t.content[:2] == b"PK"
    rep = client.post("/api/paperwork/check", params={"filename": "t.xlsx"}, content=t.content).json()
    assert rep["ok"], rep["errors"]
    assert rep["summary"]["paperwork_rows"] >= 1 and rep["summary"]["charge_rows"] == 3
    assert client.get("/api/paperwork/overview").json()["totals"]["pending_count"] == 0  # checking saves nothing
    done = client.post("/api/paperwork/upload", params={"filename": "t.xlsx"}, content=t.content).json()
    assert done["loaded"] and done["saved"]["charges"] == 3 and done["saved"]["approved"] == 1
    ov = client.get("/api/paperwork/overview").json()
    assert ov["totals"]["pending_count"] == 2 and {c["source"] for c in ov["pending"]} == {"upload"}
    # the same file again bills nothing twice
    again = client.post("/api/paperwork/upload", params={"filename": "t.xlsx"}, content=t.content).json()
    assert again["loaded"] and again["saved"]["charges"] == 0 and again["warning_count"] == 3
    # a file with mistakes: every problem is named with its row, and nothing at all is saved
    wb = openpyxl.load_workbook(io.BytesIO(t.content))
    num = wb["charges"]["A2"].value
    ws = wb["charges"]
    ws.append([num, "storage", 3, None, None, "held over the weekend", "no"])
    ws.append(["ORD-NOPE", "lumper", None, None, 90, "", ""])
    ws.append([num, "teleport fee", None, None, 90, "", ""])
    ws.append([num, "lumper", None, None, None, "no amount", ""])
    wb["paperwork"].append([num, "B1", None, None, None, "a lot"])
    buf = io.BytesIO()
    wb.save(buf)
    rep = client.post("/api/paperwork/upload", params={"filename": "bad.xlsx"}, content=buf.getvalue()).json()
    assert not rep["ok"] and not rep["loaded"] and rep["error_count"] == 4, rep["errors"]
    assert {(e["sheet"], e["row"]) for e in rep["errors"]} == {("charges", 6), ("charges", 7), ("charges", 8), ("paperwork", 4)}
    assert not any(c["code"] == "storage" for c in client.get("/api/charges").json())
    # a plain .csv of charges works too, with the names people use for the columns
    csv = f"Load Number,Type,Hours,Reason\n{num},wait time,3,dock was backed up\n".encode()
    rep = client.post("/api/paperwork/upload", params={"filename": "charges.csv"}, content=csv).json()
    assert rep["loaded"] and rep["saved"]["charges"] == 1, rep
    c = client.get("/api/charges").json()[0]
    assert c["code"] == "detention" and c["amount"] == 225.0 and c["order"] == num
    assert client.post("/api/paperwork/check", params={"filename": "x.xlsx"}, content=b"not a workbook").json()["ok"] is False


def test_a_claim_is_filed_decided_and_paid(client):
    step(client, 60 * 34)
    o = orders(client, "invoiced")[0]
    h = link(client, o["customer_id"])
    staff_token = client.headers.pop("Authorization")
    r = client.post(f"/api/portal/shipments/{o['id']}/claims", json={"kind": "damage", "description": "Two cartons crushed on pallet 3", "amount_claimed": 640}, headers=h)
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["status"] == "open" and c["number"].startswith("CLM") and "filed_by" not in c
    assert client.post(f"/api/portal/shipments/{o['id']}/claims", json={"kind": "damage", "description": "x", "amount_claimed": 5}, headers=h).status_code == 400
    assert client.post(f"/api/claims/{c['id']}/decide", json={"action": "approve"}, headers=h).status_code == 403
    client.headers["Authorization"] = staff_token
    assert client.get("/api/paperwork/overview").json()["totals"]["open_claims"] == 1
    assert client.post(f"/api/claims/{c['id']}/decide", json={"action": "pay"}).status_code == 400
    assert client.post(f"/api/claims/{c['id']}/decide", json={"action": "approve", "amount_settled": 9999}).status_code == 400
    assert client.post(f"/api/claims/{c['id']}/decide", json={"action": "approve", "amount_settled": 400, "resolution": "One carton was resaleable"}).json()["status"] == "approved"
    cost = client.get(f"/api/orders/{o['id']}").json()["cost"]
    assert client.post(f"/api/claims/{c['id']}/decide", json={"action": "pay"}).json()["status"] == "paid"
    assert client.get(f"/api/orders/{o['id']}").json()["cost"] == pytest.approx(cost + 400, abs=0.02)
    seen = client.get(f"/api/portal/shipments/{o['id']}/paperwork", headers=h).json()["claims"][0]
    assert seen["status"] == "paid" and seen["amount_settled"] == 400 and seen["resolution"] == "One carton was resaleable"
    not_yet = orders(client, "booked")[0]
    assert client.post(f"/api/orders/{not_yet['id']}/claims", json={"kind": "loss", "description": "never arrived", "amount_claimed": 100}).status_code == 400
