"""Owner/mTLS-paired ECHO label-based profile sync and Chromium scope tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient

from nova.main import app
from nova.controllers import echo_profiles_controller as profiles
from nova.controllers import echo_account_controller as pairing

with TemporaryDirectory(prefix="echo-profiles-test-") as directory:
    pairing.DB=Path(directory)/"pairing.db"
    profiles.DB=Path(directory)/"profiles.db"
    c=TestClient(app)
    a=c.post("/api/echo-profiles/pair/start",json={"device_name":"ECHO Android"})
    assert a.status_code==200,a.text
    body=a.json()
    pair={"code":body["code"],"secret":body["secret"]}
    assert c.post("/api/echo-profiles/pair/poll",json=pair).json()["status"]=="waiting"
    assert c.post("/api/echo-profiles/pair/approve",
                  json={"code":body["code"]},headers={"Origin":"https://testserver"}).status_code==401
    with patch.object(pairing,"require_user",return_value=123):
        approved=c.post("/api/echo-profiles/pair/approve",
                        json={"code":body["code"]},headers={"Origin":"https://testserver"})
    assert approved.status_code==200,approved.text
    token=c.post("/api/echo-profiles/pair/poll",json=pair).json()["token"]
    headers={"Authorization":"Bearer "+token}

    assert c.get("/api/echo-profiles/profiles").status_code==401
    assert c.get("/api/echo-profiles/me",headers=headers).json()["owner_id"]==123
    personal=c.post("/api/echo-profiles/profiles",json={"label":"  Test@Example.com "},headers=headers)
    assert personal.status_code==200,personal.text
    personal_key=personal.json()["profile_key"]
    same=c.post("/api/echo-profiles/profiles",json={"label":"test@example.com"},headers=headers)
    assert same.json()["profile_key"]==personal_key
    work=c.post("/api/echo-profiles/profiles",json={"label":"work@example.com"},headers=headers)
    work_key=work.json()["profile_key"]
    assert work_key!=personal_key

    data={"tabs":[{"id":"tab1","url":"https://example.com/a","title":"Personal page"}]}
    first=c.put(f"/api/echo-profiles/profiles/{personal_key}/devices/android01/tabs",json=data,headers=headers)
    assert first.status_code==200,first.text
    second=c.get(f"/api/echo-profiles/profiles/{work_key}/tabs",headers=headers)
    assert second.status_code==200 and not second.json()["tabs"],second.text
    bad=c.put(f"/api/echo-profiles/profiles/{work_key}/devices/android01/tabs",
              json={"tabs":[{"id":"x","url":"file:///etc/passwd","title":"bad"}]},headers=headers)
    assert bad.status_code==422,bad.text
    assert c.get(f"/api/echo-profiles/profiles/{personal_key}/tabs").status_code==401

    with patch.object(pairing,"require_user",return_value=123), patch.object(profiles,"require_user",return_value=123):
        account_list=c.get("/api/echo-profiles/profiles")
        assert account_list.status_code==200,account_list.text
        assert len(account_list.json()["profiles"])==2
        # owner approval must be same-site
        bad_bind=c.post("/api/echo-profiles/browser-binding",
                        json={"profile_key":personal_key})
        assert bad_bind.status_code==403,bad_bind.text
        good_bind=c.post("/api/echo-profiles/browser-binding",json={"profile_key":personal_key},
                         headers={"Origin":"https://testserver"})
        assert good_bind.status_code==200,good_bind.text

    def pretend_live():return [{"device_id":"nova-browser","tab_id":"live1",
        "url":"https://www.google.com/search?q=hello","title":"Google","updated_at":"live"}]
    with patch.object(profiles,"_live",side_effect=pretend_live):
        personal_result=c.get(f"/api/echo-profiles/profiles/{personal_key}/tabs",headers=headers).json()
        work_result=c.get(f"/api/echo-profiles/profiles/{work_key}/tabs",headers=headers).json()
        assert any(t["device_id"]=="nova-browser" for t in personal_result["tabs"]),personal_result
        assert not any(t["device_id"]=="nova-browser" for t in work_result["tabs"]),work_result
        assert not any(t["url"].startswith("file:") for t in personal_result["tabs"]),personal_result

    # An unrelated NOVA owner must not access another owner's profiles.
    with patch.object(profiles,"require_user",return_value=456):
        other=c.get("/api/echo-profiles/profiles")
        assert other.status_code==200 and not other.json()["profiles"]

    out=c.delete("/api/echo-profiles/session",headers=headers)
    assert out.status_code==200,out.text
    assert c.get(f"/api/echo-profiles/profiles/{personal_key}/tabs",headers=headers).status_code==401

print("ECHO_PROFILE_SCOPING_OK: pairing, profile label, device token, cross-profile isolation, Chromium binding, revocation")
