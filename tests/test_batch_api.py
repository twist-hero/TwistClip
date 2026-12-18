from apps.api.main import app
from fastapi.testclient import TestClient


def test_batch_create_two_items_without_analyse():
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/projects/batch",
            json={
                "items": [
                    {"path": "first.mp4", "title": "First"},
                    {"path": "second.mp4", "title": "Second"},
                ],
                "analyse": False,
            },
            headers={"x-twistclip": "1"},
        )
        assert r.status_code == 201
        data = r.json()
        assert data["count"] == 2
        assert len(data["projects"]) == 2
        assert [p["title"] for p in data["projects"]] == ["First", "Second"]
        assert data["jobs"] == []