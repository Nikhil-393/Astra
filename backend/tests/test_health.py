from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_liveness_matches_api_contract() -> None:
    response = client.get("/api/v1/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_http_errors_match_api_error_envelope() -> None:
    response = client.post("/api/v1/health/live")

    assert response.status_code == 405
    error = response.json()["error"]
    assert error["code"] == "REQUEST_FAILED"
    assert error["message"] == "Method Not Allowed"
    assert error["request_id"]
    assert error["details"] == []


def test_readiness_checks_database(monkeypatch) -> None:
    called = False

    def check_database() -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(
        "app.api.v1.endpoints.health.check_database_connection",
        check_database,
    )
    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert called


def test_readiness_returns_service_unavailable_when_database_is_down(monkeypatch) -> None:
    def fail_connection() -> None:
        from sqlalchemy.exc import OperationalError

        raise OperationalError("SELECT 1", {}, RuntimeError("unavailable"))

    monkeypatch.setattr(
        "app.api.v1.endpoints.health.check_database_connection",
        fail_connection,
    )
    response = client.get("/api/v1/health/ready")

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "SERVICE_UNAVAILABLE"
    assert error["message"] == "Database connection is unavailable."
    assert error["request_id"]


def test_readiness_returns_service_unavailable_when_schema_revision_is_wrong(monkeypatch) -> None:
    from app.db.session import SchemaRevisionError

    def fail_revision() -> None:
        raise SchemaRevisionError("unversioned database")

    monkeypatch.setattr(
        "app.api.v1.endpoints.health.check_database_connection",
        fail_revision,
    )
    response = client.get("/api/v1/health/ready")

    assert response.status_code == 503
    assert response.json()["error"]["message"] == "Database schema revision is not ready."
