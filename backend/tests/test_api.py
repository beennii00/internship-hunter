
from app.services import policy
from tests.test_policy import outreach


def test_health_and_seed(client):
    h = client.get("/api/health").json()
    assert h["database"] is True and h["integrations"]["llm"] is False
    p = client.get("/api/profile").json()
    assert p["university"] == "Example University" and p["hints"]["note"].startswith("Example values")


def test_profile_update_and_sections(client):
    body = client.get("/api/profile").json()
    body["full_name"] = "Test User"
    assert client.put("/api/profile", json=body).json()["full_name"] == "Test User"
    s = client.post("/api/profile/skills", json={"name": "C#", "category": "language"}).json()
    assert s["verified"] is True and s["source"] == "manual"
    assert client.post("/api/profile/skills", json={"name": ""}).status_code == 422
    assert client.post("/api/profile/nope", json={}).status_code == 404
    assert client.delete(f"/api/profile/skills/{s['id']}").json() == {"ok": True}


def test_master_cv_upload_is_immutable_and_deduped(client):
    files = {"file": ("cv.txt", b"Jane Doe\nSkills: C#, Flutter\nUPV", "text/plain")}
    d1 = client.post("/api/documents", files=files, data={"kind": "MASTER_CV", "language": "en"}).json()
    d2 = client.post("/api/documents", files=files, data={"kind": "MASTER_CV", "language": "en"}).json()
    assert d1["id"] == d2["id"] and d1["is_master"]
    assert client.get(f"/api/documents/{d1['id']}/text").json()["text"].startswith("Jane Doe")
    assert client.post(f"/api/documents/{d1['id']}/parse-cv").status_code == 503  # no model running: honest error
    bad = client.post("/api/documents", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 400


def test_import_cv_writes_verified_rows(client):
    body = {"full_name": "Jane Doe", "skills": [{"name": "C#"}, {"name": "Flutter"}],
            "education": [{"institution": "UPV", "degree": "Computer Engineering"}],
            "languages": [{"name": "English", "level": "B2"}]}
    assert client.post("/api/profile/import-cv", json=body).json()["skills"] == 2
    assert client.post("/api/profile/import-cv", json=body).json()["skills"] == 0  # no duplicates
    skills = client.get("/api/profile/skills").json()
    assert all(s["verified"] and s["source"] == "cv" for s in skills)


def test_approval_flow_executes_exact_payload_once(client, db, fake_sender):
    r = policy.submit(db, outreach(to="talent@newco.es"))
    ap_id = r["approval_id"]
    pending = client.get("/api/approvals").json()
    assert pending[0]["payload"]["to"] == "talent@newco.es"
    res = client.post(f"/api/approvals/{ap_id}/approve", json={"note": "ok", "trust_destination": True}).json()
    assert res["execution"]["status"] == "OK" and len(fake_sender) == 1
    assert client.post(f"/api/approvals/{ap_id}/approve", json={}).status_code == 409
    assert "newco.es" in client.get("/api/settings").json()["approved_domains"]
    assert any(l["external"] and l["outcome"] == "OK" for l in client.get("/api/logs").json())


def test_settings_validation(client):
    assert client.put("/api/settings/max_emails_per_day", json={"value": "lots"}).status_code == 422
    assert client.put("/api/settings/max_emails_per_day", json={"value": 3}).json()["value"] == 3
    assert client.put("/api/settings/bogus", json={"value": 1}).status_code == 404


