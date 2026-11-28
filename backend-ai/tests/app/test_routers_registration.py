"""Tests for application router registration."""

from src.app.factory import create_app


def test_app_registers_core_routes():
    app = create_app()
    # Starlette 1.x exposes included routers as proxy objects in app.routes;
    # the OpenAPI schema is the stable, public view of registered paths.
    paths = set(app.openapi()["paths"].keys())

    expected = {
        "/health",
        "/chat/query",
        "/chat/upload",
        "/companies/",
        "/compare/",
        "/portfolios/",
        "/alerts/",
        "/watchlists/",
        "/timeline/",
        "/screens/",
        "/users/{user_id}",
    }

    for path in expected:
        assert path in paths
