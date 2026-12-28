MCP_PATH = "/mcp"
TOKEN_PREFIX = "yamsa_mcp_"  # noqa: S105 - a public marker, not a secret
TOKEN_LIFETIME_DAYS = (30, 90, 365)
DEFAULT_TOKEN_LIFETIME_DAYS = 90
RATE_LIMIT_REQUESTS = 60
RATE_LIMIT_WINDOW_SECONDS = 60

# The first entry is the stateless revision; the rest open with an `initialize` handshake.
MODERN_PROTOCOL_VERSION = "2026-07-28"
LEGACY_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
SUPPORTED_PROTOCOL_VERSIONS = (MODERN_PROTOCOL_VERSION, *LEGACY_PROTOCOL_VERSIONS)

# A browser page on claude.ai may send its own Origin; server-side clients send none. Cookies are
# never read, so an allowed origin still needs a valid token.
EXTRA_ALLOWED_ORIGINS = ("https://claude.ai",)
