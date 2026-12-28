import pytest

from apps.mcp.sentry_scrubbing import scrub_mcp_event


class TestScrubMcpEvent:
    @pytest.mark.parametrize("path", ["/mcp", "/mcp/tokens/"])
    def test_mcp_event_loses_headers_body_and_locals(self, path: str) -> None:
        event = {
            "request": {
                "url": f"https://yamsa.example{path}",
                "headers": {"Authorization": "secret"},
                "data": "secret",
            },
            "breadcrumbs": {"values": ["secret"]},
            "exception": {"values": [{"value": "secret", "stacktrace": {"frames": [{"vars": {"token": "secret"}}]}}]},
        }

        assert "secret" not in str(scrub_mcp_event(event, {}))

    def test_transaction_name_alone_is_enough(self) -> None:
        frames = [{"vars": {"token": "secret"}}]
        event = {"transaction": "/mcp", "exception": {"values": [{"stacktrace": {"frames": frames}}]}}

        assert "secret" not in str(scrub_mcp_event(event, {}))

    def test_other_events_are_untouched(self) -> None:
        event = {"request": {"url": "https://yamsa.example/mcpx", "data": "kept"}}

        assert scrub_mcp_event(event, {}) == {"request": {"url": "https://yamsa.example/mcpx", "data": "kept"}}
