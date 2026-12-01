async def test_health(client):
    response = await client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    assert body["data"]["status"] == "ok"
    assert response.headers["X-Trace-Id"]
