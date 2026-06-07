"""Example tools the agent can call via Anthropic tool use.

Add your own tools here: append a schema to TOOLS and a handler to TOOL_HANDLERS.
Handlers must be sync, take a dict of args, and return a string.
"""
import ast
import datetime
import operator

# --- Server-side tools (run on Anthropic's side, no handler needed) -----
SERVER_TOOLS = [
    {"type": "web_search_20260209", "name": "web_search"},
]

# --- Client-side tool schemas sent to the API ----------------------------
TOOLS = [
    {
        "name": "get_current_time",
        "description": "Возвращает текущие дату и время сервера.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "calculate",
        "description": "Вычисляет арифметическое выражение, например '2 * (3 + 4)'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "Арифметическое выражение.",
                }
            },
            "required": ["expression"],
        },
    },
]

# --- Handlers -----------------------------------------------------------
_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.operand))
    raise ValueError("Недопустимое выражение")


def _get_current_time(_args: dict) -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _calculate(args: dict) -> str:
    expr = args.get("expression", "")
    try:
        result = _safe_eval(ast.parse(expr, mode="eval").body)
        return str(result)
    except Exception as exc:  # noqa: BLE001
        return f"Ошибка вычисления: {exc}"


TOOL_HANDLERS = {
    "get_current_time": _get_current_time,
    "calculate": _calculate,
}

ALL_TOOLS = TOOLS + SERVER_TOOLS


def run_tool(name: str, args: dict) -> str:
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return f"Неизвестный инструмент: {name}"
    return handler(args)
