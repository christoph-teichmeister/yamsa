import json
import logging
import traceback
from http import HTTPStatus
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from apps.mcp import constants
from apps.mcp.models import McpToken
from apps.mcp.services.token_service import McpTokenService
from apps.mcp.services.tool_error import ToolError
from apps.mcp.services.tool_registry import McpToolRegistry

logger = logging.getLogger(__name__)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
HEADER_MISMATCH = -32020
UNSUPPORTED_PROTOCOL_VERSION = -32022

META_PREFIX = "io.modelcontextprotocol/"
SERVER_INFO = {"name": "yamsa", "version": "1.0.0"}
CAPABILITIES = {"tools": {"listChanged": False}}


@method_decorator(csrf_exempt, name="dispatch")
class McpEndpointView(View):
    """Stateless MCP over Streamable HTTP: one JSON-RPC message per POST, always a JSON answer.

    Authentication is the bearer token alone. The session user is never read, which is what makes
    the CSRF exemption safe.

    Nothing here may log a token, request arguments or a tool result.
    """

    http_method_names = ("post",)

    def post(self, request: HttpRequest) -> HttpResponse:
        if not self._origin_allowed(request):
            return HttpResponse(status=HTTPStatus.FORBIDDEN)

        token = McpTokenService.authenticate(request.headers.get("Authorization", ""))
        if token is None:
            response = HttpResponse(status=HTTPStatus.UNAUTHORIZED)
            response["WWW-Authenticate"] = 'Bearer realm="yamsa"'
            return response

        if not self._within_rate_limit(token):
            response = HttpResponse(status=HTTPStatus.TOO_MANY_REQUESTS)
            response["Retry-After"] = str(constants.RATE_LIMIT_WINDOW_SECONDS)
            return response

        response = self._handle(request, token)
        response["Cache-Control"] = "no-store"
        return response

    @staticmethod
    def _origin_allowed(request: HttpRequest) -> bool:
        origin = request.headers.get("Origin")
        if origin is None:
            return True
        allowed = {
            f"{parts.scheme}://{parts.netloc}" for parts in map(urlsplit, (settings.BACKEND_URL, settings.FRONTEND_URL))
        }
        return origin in allowed or origin in constants.EXTRA_ALLOWED_ORIGINS

    @staticmethod
    def _within_rate_limit(token: McpToken) -> bool:
        # The per-process LocMemCache counts per worker, so the real limit is workers times the value.
        key = f"mcp-rate:{token.pk}"
        cache.add(key, 0, constants.RATE_LIMIT_WINDOW_SECONDS)
        try:
            count = cache.incr(key)
        except ValueError:  # entry expired between add and incr
            cache.set(key, 1, constants.RATE_LIMIT_WINDOW_SECONDS)
            count = 1
        return count <= constants.RATE_LIMIT_REQUESTS

    def _handle(self, request: HttpRequest, token: McpToken) -> HttpResponse:
        try:
            message = json.loads(request.body)
        except (ValueError, RecursionError):
            return self._error(None, PARSE_ERROR, "Parse error", status=HTTPStatus.BAD_REQUEST)
        if not self._is_request(message):
            return self._error(None, INVALID_REQUEST, "Invalid request", status=HTTPStatus.BAD_REQUEST)
        return self._handle_message(request, token, message)

    @staticmethod
    def _is_request(message: object) -> bool:
        # The id is echoed back: anything but a string or integer (NaN, say) would break the answer.
        return (
            isinstance(message, dict)
            and isinstance(message.get("method"), str)
            and isinstance(message.get("id"), str | int | None)
        )

    def _handle_message(self, request: HttpRequest, token: McpToken, message: dict) -> HttpResponse:
        if "id" not in message:
            return HttpResponse(status=HTTPStatus.ACCEPTED)

        params = message.get("params") or {}
        if not isinstance(params, dict):
            return self._error(message["id"], INVALID_PARAMS, "Invalid params", status=HTTPStatus.BAD_REQUEST)

        meta = params.get("_meta")
        meta = meta if isinstance(meta, dict) else {}
        version_header = request.headers.get("MCP-Protocol-Version")
        is_modern = f"{META_PREFIX}protocolVersion" in meta or version_header == constants.MODERN_PROTOCOL_VERSION
        if is_modern:
            refusal = self._validate_modern(request, message, params, meta)
            if refusal is not None:
                return refusal
        elif version_header is not None and version_header not in constants.LEGACY_PROTOCOL_VERSIONS:
            return self._unsupported_version(message["id"], version_header)

        return self._dispatch(token, message["id"], message["method"], params, is_modern=is_modern)

    def _validate_modern(self, request: HttpRequest, message: dict, params: dict, meta: dict) -> HttpResponse | None:
        request_id = message["id"]
        version = meta.get(f"{META_PREFIX}protocolVersion")
        expected_headers = {"MCP-Protocol-Version": version, "Mcp-Method": message["method"]}
        if message["method"] == "tools/call":
            expected_headers["Mcp-Name"] = params.get("name")

        if version is None or not isinstance(meta.get(f"{META_PREFIX}clientCapabilities"), dict):
            return self._error(request_id, INVALID_PARAMS, "Missing _meta fields", status=HTTPStatus.BAD_REQUEST)
        if any(request.headers.get(name) != value for name, value in expected_headers.items()):
            return self._error(request_id, HEADER_MISMATCH, "Header mismatch", status=HTTPStatus.BAD_REQUEST)
        if version != constants.MODERN_PROTOCOL_VERSION:
            return self._unsupported_version(request_id, version)
        return None

    def _dispatch(
        self, token: McpToken, request_id: object, method: str, params: dict, *, is_modern: bool
    ) -> HttpResponse:
        cacheable = {"ttlMs": 0, "cacheScope": "private"} if is_modern else {}

        if method == "tools/call":
            return self._call_tool(token, request_id, params, is_modern=is_modern)
        if method == "tools/list":
            return self._result(request_id, {"tools": list(McpToolRegistry.TOOLS), **cacheable}, is_modern=is_modern)
        if method == "server/discover" and is_modern:
            result = {
                "supportedVersions": list(constants.SUPPORTED_PROTOCOL_VERSIONS),
                "capabilities": CAPABILITIES,
                **cacheable,
            }
            return self._result(request_id, result, is_modern=True)
        if method == "initialize" and not is_modern:
            requested = params.get("protocolVersion")
            supported = constants.LEGACY_PROTOCOL_VERSIONS
            result = {
                "protocolVersion": requested if requested in supported else supported[0],
                "capabilities": CAPABILITIES,
                "serverInfo": SERVER_INFO,
            }
            return self._result(request_id, result, is_modern=False)
        if method == "ping" and not is_modern:
            return self._result(request_id, {}, is_modern=False)

        # The stateless revision wants 404 here; legacy clients read a 404 as a lost session.
        status = HTTPStatus.NOT_FOUND if is_modern else HTTPStatus.OK
        return self._error(request_id, METHOD_NOT_FOUND, "Method not found", status=status)

    def _call_tool(self, token: McpToken, request_id: object, params: dict, *, is_modern: bool) -> HttpResponse:
        tool = McpToolRegistry.get(params.get("name"))
        if tool is None:
            return self._error(request_id, INVALID_PARAMS, "Unknown tool")

        try:
            data = McpToolRegistry.call(user=token.user, tool=tool, arguments=params.get("arguments") or {})
        except ToolError as error:
            result = {"content": [{"type": "text", "text": str(error)}], "isError": True}
        except Exception as error:  # noqa: BLE001 - a traceback message or local could carry user data
            logger.error(  # noqa: TRY400 - logger.exception would log the message
                "MCP tool %s failed (%s)\n%s",
                tool["name"],
                type(error).__name__,
                "".join(traceback.format_tb(error.__traceback__)),
            )
            return self._error(request_id, INTERNAL_ERROR, "Internal error")
        else:
            result = {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                "structuredContent": data,
                "isError": False,
            }
        return self._result(request_id, result, is_modern=is_modern)

    @staticmethod
    def _result(request_id: object, result: dict, *, is_modern: bool) -> JsonResponse:
        if is_modern:
            result = {"resultType": "complete", **result, "_meta": {f"{META_PREFIX}serverInfo": SERVER_INFO}}
        return JsonResponse({"jsonrpc": "2.0", "id": request_id, "result": result})

    @staticmethod
    def _error(
        request_id: object, code: int, message: str, *, status: int = HTTPStatus.OK, data: dict | None = None
    ) -> JsonResponse:
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return JsonResponse({"jsonrpc": "2.0", "id": request_id, "error": error}, status=status)

    def _unsupported_version(self, request_id: object, requested: object) -> JsonResponse:
        return self._error(
            request_id,
            UNSUPPORTED_PROTOCOL_VERSION,
            "Unsupported protocol version",
            status=HTTPStatus.BAD_REQUEST,
            data={"supported": list(constants.SUPPORTED_PROTOCOL_VERSIONS), "requested": requested},
        )
