from apps.account.models import User
from apps.mcp.services.room_data_service import McpRoomDataService
from apps.mcp.services.tool_error import ToolError


def _schema(properties: dict, required: tuple = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


_ROOM_ID = {"type": "string", "description": "room_id as returned by list_rooms"}
_ANNOTATIONS = {"readOnlyHint": True, "openWorldHint": False}


class McpToolRegistry:
    TOOLS = (
        {
            "name": "list_rooms",
            "title": "List rooms",
            "description": "List the rooms you are a member of, with your open balance per currency.",
            "inputSchema": _schema({}),
            "annotations": _ANNOTATIONS,
        },
        {
            "name": "get_room",
            "title": "Get room",
            "description": "Members (names) and open debts of one of your rooms.",
            "inputSchema": _schema({"room_id": _ROOM_ID}, ("room_id",)),
            "annotations": _ANNOTATIONS,
        },
        {
            "name": "list_expenses",
            "title": "List expenses",
            "description": "Expenses of one of your rooms, newest first. Pass next_cursor as cursor for the next page.",
            "inputSchema": _schema(
                {
                    "room_id": _ROOM_ID,
                    "search": {"type": "string", "description": "Matches description or payer name"},
                    "category": {"type": "string", "description": "Category slug"},
                    "currency": {"type": "string", "description": "Currency code, e.g. EUR"},
                    "cursor": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": McpRoomDataService.MAX_PAGE_SIZE},
                },
                ("room_id",),
            ),
            "annotations": _ANNOTATIONS,
        },
    )
    _TYPES = {"string": str, "integer": int}

    @classmethod
    def get(cls, name: object) -> dict | None:
        return next((tool for tool in cls.TOOLS if tool["name"] == name), None)

    @classmethod
    def call(cls, *, user: User, tool: dict, arguments: object) -> dict:
        schema = tool["inputSchema"]
        if not isinstance(arguments, dict) or set(arguments) - set(schema["properties"]):
            msg = "Unknown arguments."
            raise ToolError(msg)
        if set(schema["required"]) - set(arguments):
            msg = "Missing required arguments."
            raise ToolError(msg)
        for key, value in arguments.items():
            expected = cls._TYPES[schema["properties"][key]["type"]]
            # bool is a subclass of int.
            if not isinstance(value, expected) or isinstance(value, bool):
                msg = f"Argument {key} has the wrong type."
                raise ToolError(msg)
            # NUL and lone surrogates are valid JSON but no database accepts them.
            if isinstance(value, str) and ("\x00" in value or any("\ud800" <= char <= "\udfff" for char in value)):
                msg = f"Argument {key} contains invalid characters."
                raise ToolError(msg)

        return getattr(McpRoomDataService(user=user), tool["name"])(**arguments)
