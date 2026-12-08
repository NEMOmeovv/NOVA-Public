"""Google OAuth web settings API: owner-only, CSRF-protected, secrets not leaked."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from nova.main import app
from nova.controllers import echo_google_browser_controller as module

client=TestClient(app)
assert client.get("/api/echo-google-browser/oauth-config").status_code==401
credentials={"client_id":"1234567890-abcdefghijklmnop.apps.googleusercontent.com",
             "client_secret":"test-only-oauth-client-secret"}
assert client.post("/api/echo-google-browser/oauth-config",
                   json=credentials,headers={"Origin":"https://testserver"}).status_code==401

with TemporaryDirectory(prefix="nova-oauth-config-test-") as base:
    previous={k:os.environ.get(k) for k in [
        "ECHO_GOOGLE_CLIENT_ID","ECHO_GOOGLE_CLIENT_SECRET","ECHO_PUBLIC_BASE_URL"]}
    try:
        with patch.object(module,"OAUTH_SECRETS_DIR",Path(base)), \
             patch.object(module,"OAUTH_SECRETS",Path(base)/"oauth.env"), \
             patch.object(module,"require_user",return_value=1):
            assert client.post("/api/echo-google-browser/oauth-config",
                              json=credentials).status_code==403
            invalid=client.post("/api/echo-google-browser/oauth-config",
                json={**credentials,"client_secret":"bad'\\nEXPLOIT='key"},
                headers={"Origin":"https://testserver"})
            assert invalid.status_code==422
            approved=client.post("/api/echo-google-browser/oauth-config",
                json=credentials,headers={"Origin":"https://testserver"})
            assert approved.status_code==200,approved.text
            assert credentials["client_secret"] not in approved.text
            stored=Path(base)/"oauth.env"
            assert stored.exists()
            assert stored.stat().st_mode & 0o077==0
            assert credentials["client_secret"] in stored.read_text()
            public=client.get("/api/echo-google-browser/oauth-config")
            assert public.status_code==200
            assert public.json()["configured"]
            assert credentials["client_secret"] not in public.text
    finally:
        for k,v in previous.items():
            if v is None:os.environ.pop(k,None)
            else:os.environ[k]=v
print("NOVA_GOOGLE_OAUTH_SETTINGS_SECURITY_OK")
