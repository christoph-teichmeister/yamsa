"""Strip everything from a Sentry event of an MCP request that could carry a token or user data.

Sentry runs with `send_default_pii`, so without this it would ship the Authorization header, the
JSON-RPC body, the new token's page and stack frame locals.
"""

from urllib.parse import urlsplit

from apps.mcp.constants import MCP_PATH


def _is_mcp_event(event: dict) -> bool:
    # Either is enough: the URL comes from the WSGI layer, the transaction name from the URL pattern,
    # and an event must not slip through because one of them is missing.
    paths = (urlsplit(event.get("request", {}).get("url") or "").path, event.get("transaction") or "")
    return any(path == MCP_PATH or path.startswith(f"{MCP_PATH}/") for path in paths)


def scrub_mcp_event(event: dict, hint: dict) -> dict:
    if not _is_mcp_event(event):
        return event

    request = event.get("request", {})
    event["request"] = {key: request[key] for key in ("url", "method") if key in request}
    for key in ("breadcrumbs", "extra", "spans"):
        event.pop(key, None)
    for container in ("exception", "threads"):
        for value in (event.get(container) or {}).get("values", []):
            value.pop("value", None)
            for frame in (value.get("stacktrace") or {}).get("frames", []):
                frame.pop("vars", None)
    return event
