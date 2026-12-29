"""Strip everything from a Sentry event of an MCP request that could carry a token or user data.

Sentry collects headers, user data and stack frame locals (`apps/config/sentry.py`), so without this
it would ship them for the MCP endpoint and the new token's page too. This covers error events only;
MCP requests are kept out of tracing by the traces sampler.
"""

from urllib.parse import urlsplit

from apps.mcp.constants import MCP_PATH


def is_mcp_path(path: str) -> bool:
    return path == MCP_PATH or path.startswith(f"{MCP_PATH}/")


def _is_mcp_event(event: dict) -> bool:
    # Either is enough: the URL comes from the WSGI layer, the transaction name from the URL pattern,
    # and an event must not slip through because one of them is missing.
    paths = (urlsplit(event.get("request", {}).get("url") or "").path, event.get("transaction") or "")
    return any(is_mcp_path(path) for path in paths)


def scrub_mcp_event(event: dict, hint: dict) -> dict:
    if not _is_mcp_event(event):
        return event

    request = event.get("request", {})
    event["request"] = {key: request[key] for key in ("url", "method") if key in request}
    for key in ("breadcrumbs", "extra"):
        event.pop(key, None)
    for container in ("exception", "threads"):
        for value in (event.get(container) or {}).get("values", []):
            value.pop("value", None)
            for frame in (value.get("stacktrace") or {}).get("frames", []):
                frame.pop("vars", None)
    return event
