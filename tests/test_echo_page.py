"""Protected NOVA /echo page and ECHO Workspace reverse proxy smoke tests."""
from unittest.mock import patch
from fastapi.testclient import TestClient
from nova.main import app

client=TestClient(app)
without_page=client.get("/echo",follow_redirects=False)
assert without_page.status_code==303,without_page.text
without_workspace=client.get("/echo/workspace/health")
assert without_workspace.status_code==401,without_workspace.text

with (
    patch("nova.controllers.echo_controller.current_user",return_value={"id":"test-owner"}),
    patch("nova.controllers.echo_controller.require_user",return_value={"id":"test-owner"}),
):
    page=client.get("/echo")
    assert page.status_code==200,page.text
    assert "ECHO Web Workspace" in page.text
    assert "NOVA 인증서 발급" in page.text
    workspace=client.get("/echo/workspace/")
    assert workspace.status_code==200,workspace.text[:200]
    assert "/echo/workspace/static/app.js" in workspace.text
    assert 'src="/static/app.js"' not in workspace.text
    js=client.get("/echo/workspace/static/app.js")
    assert js.status_code==200,js.text[:200]
    assert "/echo/workspace/api/browser/status" in js.text
    assert '"/api/browser/status"' not in js.text
    status=client.get("/echo/workspace/api/browser/status")
    assert status.status_code==200,status.text[:300]
    bad=client.get("/echo/workspace/api/secret")
    assert bad.status_code==404,bad.text
    csrf=client.post("/echo/workspace/api/browser/start")
    assert csrf.status_code==403,csrf.text

print("NOVA_ECHO_TEST_OK: login-required; workspace HTML/JS routed; status proxied; path & CSRF protections")
