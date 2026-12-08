"""NOVA ECHO owner-approved mobile pairing, token isolation and Chromium tab mirror."""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import nova.controllers.echo_account_controller as sync
from nova.main import app

with tempfile.TemporaryDirectory(prefix="nova-echo-sync-test-") as directory:
    sync.DB=Path(directory)/"echo.db"
    c=TestClient(app)
    owner_header={"Origin":"https://testserver"}
    started=c.post("/api/echo-account/pair/start",json={"device_name":"Pixel"}).json()
    assert len(started["code"])==8 and len(started["secret"])>32,started
    polled=c.post("/api/echo-account/pair/poll",json={"code":started["code"],"secret":started["secret"]})
    assert polled.status_code==200 and polled.json()["status"]=="waiting"
    denied=c.post("/api/echo-account/pair/approve",json={"code":started["code"]},headers=owner_header)
    assert denied.status_code==401,denied.text
    with patch.object(sync,"require_user",return_value=31):
        denied=c.post("/api/echo-account/pair/approve",json={"code":started["code"]})
        assert denied.status_code==403,denied.text
        approval=c.post("/api/echo-account/pair/approve",
                        json={"code":started["code"]},headers=owner_header)
        assert approval.status_code==200,approval.text
        duplicate=c.post("/api/echo-account/pair/approve",
                         json={"code":started["code"]},headers=owner_header)
        assert duplicate.status_code==410,duplicate.text
    completed=c.post("/api/echo-account/pair/poll",json={"code":started["code"],"secret":started["secret"]})
    assert completed.status_code==200,completed.text
    token=completed.json()["token"]
    assert completed.json()["owner_id"]==31
    again=c.post("/api/echo-account/pair/poll",json={"code":started["code"],"secret":started["secret"]})
    assert again.status_code==401 or again.status_code==410,again.text
    headers={"Authorization":"Bearer "+token}
    me=c.get("/api/echo-account/me",headers=headers)
    assert me.status_code==200 and me.json()["owner_id"]==31,me.text
    bad_write=c.put("/api/echo-account/devices/nova-browser/tabs",json={"tabs":[]},headers=headers)
    assert bad_write.status_code==400
    bad_url=c.put("/api/echo-account/devices/android01/tabs",
                  json={"tabs":[{"id":"tab1","url":"file:///etc/passwd","title":"bad"}]},headers=headers)
    assert bad_url.status_code==422
    added=c.put("/api/echo-account/devices/android01/tabs",
                json={"tabs":[{"id":"tab1","url":"https://example.org/path","title":"Example"}]},headers=headers)
    assert added.status_code==200,added.text
    tabs=c.get("/api/echo-account/tabs",headers=headers)
    assert tabs.status_code==200,tabs.text
    assert any(x["device_id"]=="android01" and x["title"]=="Example" for x in tabs.json()["tabs"])
    assert c.get("/api/echo-account/tabs").status_code==401

    class DummyResponse:
        def raise_for_status(self): return None
        def json(self): return {"running":True,"tabs":[
            {"id":"nova-target","url":"https://mozilla.org/","title":"NOVA Firefox"},
            {"id":"bad","url":"chrome://settings","title":"private"},
        ]}
    with patch("httpx.AsyncClient.get",return_value=DummyResponse()):
        tabs=c.get("/api/echo-account/tabs",headers=headers).json()
    assert any(x["device_id"]=="nova-browser" and x["tab_id"]=="nova-target" for x in tabs["tabs"]),tabs
    assert not any(x["url"].startswith("chrome:") for x in tabs["tabs"])

    # A second owner cannot see the first owner's stored Android tabs.
    with patch.object(sync,"require_user",return_value=99):
        owner2=c.get("/api/echo-account/tabs")
        assert owner2.status_code==200 and not any(x["device_id"]=="android01" for x in owner2.json()["tabs"])
    deleted=c.delete("/api/echo-account/session",headers=headers)
    assert deleted.status_code==200
    assert c.get("/api/echo-account/tabs",headers=headers).status_code==401
print("NOVA_ECHO_OWNER_SYNC_OK: one-use pairing; 401; owner isolation; token revoke; tab sync; live NOVA browser")
