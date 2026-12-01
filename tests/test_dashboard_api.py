import uuid
import httpx
import pytest
import redis
from fastapi.testclient import TestClient

from backend.config import settings
from backend.main import app as live_app
from backend.middleware.rate_limiter import clear_local_block_cache


def _is_redis_available() -> bool:
    try:
        client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5)
        return client.ping() is True
    except Exception:
        return False


requires_live_redis = pytest.mark.skipif(
    not _is_redis_available(),
    reason=f"Live Redis not reachable at {settings.REDIS_URL}",
)


@requires_live_redis
def test_dashboard_stats_ml_telemetry_and_logs_endpoints():
    clear_local_block_cache()
    test_ip = f"192.168.88.{uuid.uuid4().hex[:6]}"

    with TestClient(live_app) as client:
        # Trigger real traffic with CORS origin header
        resp = client.get(
            "/api/v1/ping",
            headers={
                "Origin": "http://localhost:5173",
                "X-Forwarded-For": test_ip,
                "User-Agent": "Mozilla/5.0",
            },
        )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") in ("http://localhost:5173", "*")

        stats = client.get("/api/stats?range=15m")
        assert stats.status_code == 200
        stats_data = stats.json()
        assert stats_data["redis_connected"] is True
        assert stats_data["totals"]["allowed"] >= 1
        assert len(stats_data["series"]) > 0
        assert "is_static" in stats_data["feature_importances"]

        ml_tel = client.get("/api/ml/telemetry")
        assert ml_tel.status_code == 200
        ml_data = ml_tel.json()
        assert ml_data["ml_model"]["loaded"] is True
        assert ml_data["offline_evaluation"]["roc_auc"] > 0.9
        assert len(ml_data["score_distribution"]) == 5

        logs = client.get("/api/logs/recent?limit=20&status=200")
        assert logs.status_code == 200
        logs_data = logs.json()
        assert logs_data["batch_pipeline"]["chunk_size"] == 10000
        assert any(ev["identifier"] == f"ip:{test_ip}" for ev in logs_data["events"])


@requires_live_redis
def test_dashboard_blocklist_crud_and_settings_patch():
    clear_local_block_cache()
    target_ip = f"203.0.113.{uuid.uuid4().hex[:6]}"

    with TestClient(live_app) as client:
        # Manual block via POST /api/blocklist
        post_res = client.post(
            "/api/blocklist",
            json={"ip": target_ip, "ttl_seconds": 120, "reason": "manual_admin_block"},
        )
        assert post_res.status_code == 201
        assert post_res.json()["identifier"] == f"ip:{target_ip}"

        # Appears in GET /api/blocklist and blocks traffic with 403
        list_res = client.get("/api/blocklist").json()
        assert any(e["identifier"] == f"ip:{target_ip}" for e in list_res["entries"])
        blocked_req = client.get("/api/v1/ping", headers={"X-Forwarded-For": target_ip})
        assert blocked_req.status_code == 403

        # Unblock via DELETE /api/blocklist/{ip}
        del_res = client.delete(f"/api/blocklist/{target_ip}")
        assert del_res.status_code == 200
        assert del_res.json()["unblocked"] is True

        # Unblocked IP can access gateway again
        allowed_req = client.get("/api/v1/ping", headers={"X-Forwarded-For": target_ip})
        assert allowed_req.status_code == 200

        # Test GET & PATCH /api/settings, then POST /api/settings/reset
        patched = client.patch(
            "/api/settings",
            json={"rate_limit_max_requests": 250, "ml_threshold": 0.8},
        )
        assert patched.status_code == 200
        assert patched.json()["rate_limit_max_requests"] == 250
        assert patched.json()["ml_threshold"] == 0.8

        reset_res = client.post("/api/settings/reset")
        assert reset_res.status_code == 200
        assert reset_res.json()["reset"] is True
        assert reset_res.json()["rate_limit_max_requests"] == settings.RATE_LIMIT_MAX_REQUESTS


@requires_live_redis
def test_admin_auth_enforcement():
    original_key = settings.ADMIN_API_KEY
    settings.ADMIN_API_KEY = "test-prahari-secret-key"
    try:
        with TestClient(live_app) as client:
            health = client.get("/health")
            assert health.status_code == 200
            assert health.json()["admin_auth_required"] is True

            assert client.get("/api/stats").status_code == 401
            assert client.get("/api/stats", headers={"X-Admin-Key": "wrong"}).status_code == 401
            assert (
                client.get("/api/stats", headers={"X-Admin-Key": "test-prahari-secret-key"}).status_code
                == 200
            )
            assert (
                client.get(
                    "/api/settings",
                    headers={"Authorization": "Bearer test-prahari-secret-key"},
                ).status_code
                == 200
            )
    finally:
        settings.ADMIN_API_KEY = original_key


@requires_live_redis
def test_settings_persistence_and_reverse_proxy():
    clear_local_block_cache()
    captured = {}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["xff"] = request.headers.get("x-forwarded-for")
        return httpx.Response(200, json={"upstream": "ok", "path": request.url.path})

    with TestClient(live_app) as client:
        # Unconfigured upstream returns 503
        client.post("/api/settings/reset")
        no_upstream = client.get("/proxy/orders", headers={"X-API-Key": f"proxy-a-{uuid.uuid4().hex[:4]}"})
        assert no_upstream.status_code == 503

        # Configure persistent settings + upstream URL
        patched = client.patch(
            "/api/settings",
            json={
                "rate_limit_max_requests": 321,
                "upstream_base_url": "http://mock-upstream.local",
            },
        )
        assert patched.status_code == 200
        assert patched.json()["persisted"] is True
        assert patched.json()["upstream_base_url"] == "http://mock-upstream.local"

    # Fresh lifespan startup loads persisted settings from Redis
    with TestClient(live_app) as restarted_client:
        loaded = restarted_client.get("/api/settings")
        assert loaded.status_code == 200
        assert loaded.json()["rate_limit_max_requests"] == 321
        assert loaded.json()["upstream_base_url"] == "http://mock-upstream.local"

        # Swap AsyncClient transport with MockTransport and exercise /proxy/{path}
        restarted_client.app.state.proxy_client = httpx.AsyncClient(
            transport=httpx.MockTransport(_mock_handler)
        )
        proxied = restarted_client.get(
            "/proxy/orders/42?expand=items",
            headers={"X-API-Key": f"proxy-b-{uuid.uuid4().hex[:4]}"},
        )
        assert proxied.status_code == 200
        assert proxied.json()["upstream"] == "ok"
        assert captured["url"] == "http://mock-upstream.local/orders/42?expand=items"
        assert captured["xff"] is not None

        # Clean reset back to defaults
        restarted_client.post("/api/settings/reset")


