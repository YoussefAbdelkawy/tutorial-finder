def test_health_returns_ok(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_health_reports_which_keys_are_set(client):
    keys = client.get("/api/health").json()["keys"]

    assert keys["youtube"] is True
    assert keys["web_search"] is False


def test_health_never_returns_key_values(client):
    body = client.get("/api/health").text

    assert "test-youtube-key" not in body
