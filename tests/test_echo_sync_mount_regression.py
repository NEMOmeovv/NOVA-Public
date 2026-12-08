"""Regression: mounted ECHO PUT /v2/devices/*/tabs must not raise PydanticUserError.

The real production 500 was caused by loading sync_server.app using
importlib without adding module to sys.modules before Pydantic v2 resolves
TabsSnapshot annotations.
"""
import sys
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

from nova.main import app

module=sys.modules["nova_integrated_echo_sync"]
previous=module.DB
try:
    with tempfile.TemporaryDirectory(prefix="echo-mounted-regression-") as root:
        module.DB=Path(root)/"echo_test.db"
        module.init_db()
        with module.connect() as db:
            c=db.execute(
                "INSERT INTO google_accounts(google_sub,email,created_at) VALUES(?,?,?)",
                ("fake-test-issuer-only", "mount-test@example.invalid",module.now()))
            token,expires=module.create_session(db,c.lastrowid)
        client=TestClient(app,raise_server_exceptions=True)
        headers={"Authorization":"Bearer "+token}
        payload={
            "tabs":[{"id":"t1","url":"https://example.org/path","title":"Hello","group_id":"g1"}],
            "groups":[{"id":"g1","name":"Group 1","color":4294967295}],
        }
        result=client.put("/api/echo-sync/v2/devices/test-device-01/tabs",
                          json=payload,headers=headers)
        assert result.status_code==200,result.text
        assert result.json()["count"]==1,result.text
        snapshot=client.get("/api/echo-sync/v2/tabs",headers=headers)
        assert snapshot.status_code==200,snapshot.text
        assert len(snapshot.json()["groups"])==1,snapshot.text
        assert snapshot.json()["tabs"][0]["group_id"]=="g1",snapshot.text
        legacy=client.put("/api/echo-sync/v2/devices/test-device-01/tabs",
                          json={"tabs":[]},headers=headers)
        assert legacy.status_code==200,legacy.text
        invalid=client.put("/api/echo-sync/v2/devices/test-device-01/tabs",
                          json={"tabs":[{"url":"file:///etc/passwd","id":"t2"}]},headers=headers)
        assert invalid.status_code==422,invalid.text
        unauth=client.put("/api/echo-sync/v2/devices/test-device-01/tabs",
                          json=payload)
        assert unauth.status_code==401,unauth.text
finally:
    module.DB=previous
print("ECHO_MOUNT_PYDANTIC_BODY_200_AND_AUTH_401_AND_VALIDATION_422_OK")
