import hashlib
import io
import json
import urllib.request
from email.message import Message
from urllib.response import addinfourl

import pytest

from convertkit.core.updater import UpdateInfo, check_for_update, download_and_verify_installer


@pytest.mark.parametrize("download", [False, True], ids=["manifest", "installer"])
@pytest.mark.parametrize("scheme", ["https", "http"])
def test_update_redirects(monkeypatch, tmp_path, download, scheme):
    start = "https://updates.example.test/start"
    intermediate = "https://updates.example.test/intermediate"
    final = f"{scheme}://assets.example.test/final"
    installer = b"installer contents"
    info = UpdateInfo("9999.0.0", start, hashlib.sha256(installer).hexdigest())
    body = installer if download else json.dumps(vars(info)).encode()
    visited = []

    def open_response(self, request):
        url = request.full_url
        visited.append(url)
        headers = Message()
        if url in (start, intermediate):
            headers["Location"] = "/intermediate" if url == start else final
            response = addinfourl(io.BytesIO(), headers, url, 302)
            response.msg = "Found"
        else:
            response = addinfourl(io.BytesIO(body), headers, url, 200)
            response.msg = "OK"
        return response

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", open_response)
    monkeypatch.setattr(urllib.request.HTTPHandler, "http_open", open_response)
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: True)
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))

    def fetch():
        return download_and_verify_installer(info) if download else check_for_update(start)

    if scheme == "http":
        with pytest.raises(RuntimeError, match="Refusing insecure non-HTTPS update URL"):
            fetch()
        assert visited == [start, intermediate]
        assert not list(tmp_path.rglob("*.exe"))
    else:
        result = fetch()
        assert visited == [start, intermediate, final]
        if download:
            assert result.read_bytes() == installer
        else:
            assert result == info
