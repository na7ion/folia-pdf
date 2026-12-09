"""HTTP API tests: uploads, validation, session isolation, jobs, downloads."""
from __future__ import annotations

import io
import time
import urllib.parse
import zipfile

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from app.main import app

from .fixtures import build_all


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    return build_all(tmp_path_factory.mktemp("apifix"))


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        yield c


def upload(c: TestClient, path, name=None):
    data = path.read_bytes() if hasattr(path, "read_bytes") else path
    return c.post("/api/files", content=data,
                  headers={"x-file-name": urllib.parse.quote(name or path.name)})


def wait(c: TestClient, job_id: str, timeout=120) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = c.get(f"/api/jobs/{job_id}").json()
        if r["status"] in ("done", "failed"):
            return r
        time.sleep(0.2)
    raise AssertionError("job timed out")


def test_upload_and_validation(client, files):
    r = upload(client, files["text"])
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["kind"] == "pdf" and info["pages"] == 6 and not info["encrypted"]
    # fake PDF (extension lies)
    r = upload(client, b"MZ\x90\x00 this is an exe", "evil.pdf")
    assert r.status_code == 415 and "not a valid PDF" in r.json()["error"]
    r = upload(client, b"PK\x03\x04garbage", "archive.zip")
    assert r.status_code == 415
    r = upload(client, b"", "empty.pdf")
    assert r.status_code == 400
    # path traversal in the name is neutralised
    r = upload(client, files["png"], "../../etc/passwd.png")
    assert r.status_code == 200 and r.json()["name"] == "passwd.png"


def test_session_isolation(client, files):
    fid = upload(client, files["text"]).json()["id"]
    assert client.get(f"/api/files/{fid}/content").status_code == 200
    other = TestClient(app, client=("172.16.1.50", 50001))  # a second browser on the LAN: no session cookie
    if True:
        assert other.get(f"/api/files/{fid}/content").status_code == 404
        assert other.get(f"/api/files/{fid}/download").status_code == 404
        assert other.post("/api/jobs", json={"tool": "rotate", "files": [fid]}).status_code == 404


def test_password_flow(client, files):
    info = upload(client, files["encrypted"]).json()
    assert info["encrypted"] and info["pages"] is None
    r = client.post("/api/jobs", json={"tool": "rotate", "files": [info["id"]]})
    assert r.status_code == 423
    assert client.post(f"/api/files/{info['id']}/password", json={"password": "bad"}).status_code == 403
    r = client.post(f"/api/files/{info['id']}/password", json={"password": "secret"})
    assert r.status_code == 200 and r.json()["pages"] == 6
    job = client.post("/api/jobs", json={"tool": "rotate", "files": [info["id"]], "options": {"angle": 90}}).json()
    res = wait(client, job["id"])
    assert res["status"] == "done", res


def test_job_lifecycle_and_zip(client, files):
    fid = upload(client, files["text"]).json()["id"]
    r = client.post("/api/jobs", json={"tool": "split", "files": [fid], "options": {"mode": "every_page"}})
    assert r.status_code == 200, r.text
    res = wait(client, r.json()["id"])
    assert res["status"] == "done" and len(res["outputs"]) == 6
    out = res["outputs"][0]
    d = client.get(f"/api/files/{out['id']}/download")
    assert d.status_code == 200 and d.headers["content-disposition"].startswith("attachment")
    assert fitz.open(stream=d.content, filetype="pdf").page_count == 1
    z = client.get(f"/api/jobs/{res['id']}/zip")
    assert z.status_code == 200
    assert len(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == 6


def test_bad_options_and_user_errors(client, files):
    fid = upload(client, files["text"]).json()["id"]
    r = client.post("/api/jobs", json={"tool": "rotate", "files": [fid], "options": {"angle": 45}})
    assert r.status_code == 400 and "angle" in r.json()["error"]
    r = client.post("/api/jobs", json={"tool": "nonexistent", "files": [fid]})
    assert r.status_code == 404
    job = client.post("/api/jobs", json={"tool": "delete_pages", "files": [fid], "options": {"pages": "99"}}).json()
    res = wait(client, job["id"])
    assert res["status"] == "failed" and "does not exist" in res["error"]


def test_inspect_and_file_refs(client, files):
    fid = upload(client, files["text"]).json()["id"]
    r = client.post("/api/inspect", json={"file": fid, "pages": [0]})
    assert r.status_code == 200
    page = r.json()["pages"][0]
    assert any("Chapter 1" in ln["text"] for ln in page["lines"]) and page["links"]
    img = upload(client, files["png"]).json()["id"]
    job = client.post("/api/jobs", json={"tool": "watermark", "files": [fid], "options": {
        "mode": "image", "image_file": {"$file": img}, "pages": "1"}}).json()
    assert wait(client, job["id"])["status"] == "done"
    r = client.post("/api/jobs", json={"tool": "watermark", "files": [fid], "options": {
        "mode": "image", "image_file": {"$file": "x" * 24}}})
    assert r.status_code == 404


def test_html_never_served_inline(client, files):
    info = upload(client, files["html"]).json()
    r = client.get(f"/api/files/{info['id']}/content")
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment")


def test_delete_session(client, files):
    fid = upload(client, files["text"]).json()["id"]
    assert client.delete("/api/session").json()["ok"]
    assert client.get(f"/api/files/{fid}").status_code == 404


def test_capabilities(client):
    caps = client.get("/api/capabilities").json()
    assert "limits" in caps and caps["retention_minutes"] > 0
    assert {"eng", "deu"} <= {x["code"] for x in caps["ocr_languages"]}


def test_only_local_network_clients():
    for host in ("8.8.8.8", "203.0.113.9", "2001:4860::8888", "testclient"):
        r = TestClient(app, client=(host, 40000)).get("/api/health")
        assert r.status_code == 403, host
    for host in ("127.0.0.1", "172.16.1.142", "192.168.0.20", "10.1.2.3", "::1"):
        r = TestClient(app, client=(host, 40000)).get("/api/health")
        assert r.status_code == 200, host
