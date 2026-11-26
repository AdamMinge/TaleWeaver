from taleweaver_protocol import HealthResponse


def test_health_round_trips_through_json() -> None:
    h = HealthResponse(status="ok", server_version="0.1.0", protocol_version="1.0", database="ok")
    assert HealthResponse.model_validate_json(h.model_dump_json()) == h
