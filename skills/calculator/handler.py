"""calculator: safe maths evaluation and unit conversion.

Tool design follows mcp-server-calculator
(https://github.com/githejie/mcp-server-calculator, MIT), rewritten for
openGate with a stricter evaluator: expressions are parsed with ``ast`` and
only numbers, arithmetic operators and a fixed list of math functions are
allowed (no names, attributes, calls to anything else), with caps on
exponent and factorial sizes so a call can't hang the gateway. No network.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

MAX_EXPRESSION_CHARS = 500
MAX_EXPONENT = 10_000
MAX_INT_DIGITS = 4_000
MAX_FACTORIAL = 1_000

_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _factorial(n: float) -> int:
    if n != int(n) or n < 0:
        raise ToolError("factorial needs a whole number of 0 or more.")
    if n > MAX_FACTORIAL:
        raise ToolError(f"factorial is limited to {MAX_FACTORIAL}!.")
    return math.factorial(int(n))


def _log(x: float, base: float = math.e) -> float:
    return math.log(x, base)


_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "sqrt": math.sqrt, "cbrt": lambda x: math.copysign(abs(x) ** (1 / 3), x), "abs": abs,
    "round": lambda x, n=0: round(x, int(n)), "floor": math.floor, "ceil": math.ceil,
    "log": _log, "ln": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "degrees": math.degrees, "radians": math.radians,
    "factorial": _factorial, "gcd": lambda a, b: math.gcd(int(a), int(b)), "lcm": lambda a, b: math.lcm(int(a), int(b)),
    "min": min, "max": max, "hypot": math.hypot,
}
_CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}

# "18% of 2500" and "2500 + 18%" style percentages: a % stuck to a number and
# followed by "of", an operator, a bracket or the end. "10 % 3" stays modulo.
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)%(?=\s*(?:of\b|[)+\-*/,]|$))", re.I)


def _check_int(value: Any) -> Any:
    if isinstance(value, int) and value.bit_length() > MAX_INT_DIGITS * 3.33:
        raise ToolError("The result is too large to show.")
    return value


def _eval(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT:
                raise ToolError(f"Exponents are limited to {MAX_EXPONENT:,}.")
            if isinstance(left, int) and isinstance(right, int) and right > 0 and abs(left) > 1:
                if right * math.log10(abs(left)) > MAX_INT_DIGITS:
                    raise ToolError("The result is too large to show.")
            return _check_int(operator.pow(left, right))
        if type(node.op) in _BINARY:
            return _check_int(_BINARY[type(node.op)](left, right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS and not node.keywords:
        if len(node.args) > 10:
            raise ToolError("Too many arguments.")
        return _check_int(_FUNCTIONS[node.func.id](*[_eval(arg) for arg in node.args]))
    if isinstance(node, ast.Name):
        raise ToolError(f"Unknown name '{node.id}'. Allowed functions: {', '.join(sorted(_FUNCTIONS))}; constants: pi, e, tau.")
    raise ToolError("Only numbers, + - * / // % ** ( ) and the listed math functions are allowed.")


def evaluate(expression: str) -> Any:
    text = (expression or "").strip()
    if not text:
        raise ToolError("expression must not be empty.")
    if len(text) > MAX_EXPRESSION_CHARS:
        raise ToolError(f"expression is longer than {MAX_EXPRESSION_CHARS} characters.")
    text = text.replace("^", "**").replace("×", "*").replace("÷", "/").replace("−", "-")
    if not re.search(r"[a-z_]\s*\(", text, re.I):
        # Digit grouping (1,000,000 or Indian 2,50,000), only when no function call could use commas.
        text = re.sub(r"\b\d{1,3}(?:,\d{3})+\b|\b\d{1,3}(?:,\d{2})*,\d{3}\b", lambda m: m.group(0).replace(",", ""), text)
    text = _PERCENT.sub(r"(\1/100)", text)
    text = re.sub(r"\)\s*of\b", ")*", text, flags=re.I)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"Can't parse the expression near column {exc.offset or 0}.") from exc
    try:
        return _eval(tree)
    except ZeroDivisionError as exc:
        raise ToolError("Division by zero.") from exc
    except (ValueError, OverflowError) as exc:
        raise ToolError(f"Maths error: {exc}.") from exc
    except TypeError as exc:
        raise ToolError(f"Wrong arguments: {exc}.") from exc


def _format(value: Any) -> str:
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return f"{int(value):,}"
        return f"{value:,.10g}" if abs(value) < 1e15 else f"{value:.10g}"
    if isinstance(value, int):
        return f"{value:,}" if abs(value) < 10**30 else str(value)
    return str(value)


# Units: factor to the category's base unit (metre, kilogram, m², litre, m/s, second, byte).
_UNITS: dict[str, tuple[str, float]] = {}


def _add(category: str, factor: float, *names: str) -> None:
    for name in names:
        _UNITS[name.lower()] = (category, factor)


_add("length", 1, "m", "metre", "metres", "meter", "meters")
_add("length", 1e3, "km", "kilometre", "kilometres", "kilometer", "kilometers")
_add("length", 1e-2, "cm", "centimetre", "centimetres", "centimeter", "centimeters")
_add("length", 1e-3, "mm", "millimetre", "millimetres", "millimeter", "millimeters")
_add("length", 0.0254, "in", "inch", "inches")
_add("length", 0.3048, "ft", "foot", "feet")
_add("length", 0.9144, "yd", "yard", "yards")
_add("length", 1609.344, "mi", "mile", "miles")
_add("length", 1852, "nmi", "nautical mile", "nautical miles")
_add("mass", 1, "kg", "kilogram", "kilograms", "kilo", "kilos")
_add("mass", 1e-3, "g", "gram", "grams")
_add("mass", 1e-6, "mg", "milligram", "milligrams")
_add("mass", 1000, "t", "tonne", "tonnes", "metric ton", "metric tons")
_add("mass", 100, "quintal", "quintals")
_add("mass", 0.45359237, "lb", "lbs", "pound", "pounds")
_add("mass", 0.028349523125, "oz", "ounce", "ounces")
_add("mass", 0.0116638, "tola", "tolas")
_add("area", 1, "m2", "sq m", "square metre", "square metres", "square meter", "square meters")
_add("area", 0.09290304, "ft2", "sq ft", "sqft", "square foot", "square feet")
_add("area", 0.83612736, "yd2", "sq yd", "square yard", "square yards", "gaj")
_add("area", 1e6, "km2", "sq km", "square kilometre", "square kilometres", "square kilometer", "square kilometers")
_add("area", 4046.8564224, "acre", "acres")
_add("area", 1e4, "ha", "hectare", "hectares")
_add("volume", 1, "l", "litre", "litres", "liter", "liters")
_add("volume", 1e-3, "ml", "millilitre", "millilitres", "milliliter", "milliliters")
_add("volume", 1000, "m3", "cubic metre", "cubic metres", "cubic meter", "cubic meters")
_add("volume", 3.785411784, "gal", "gallon", "gallons", "us gallon", "us gallons")
_add("volume", 4.54609, "uk gallon", "uk gallons", "imperial gallon", "imperial gallons")
_add("volume", 0.2365882365, "cup", "cups")
_add("volume", 0.0295735295625, "fl oz", "fluid ounce", "fluid ounces")
_add("speed", 1, "m/s", "mps", "metres per second", "meters per second")
_add("speed", 1 / 3.6, "km/h", "kmh", "kph", "kmph", "kilometres per hour", "kilometers per hour")
_add("speed", 0.44704, "mph", "miles per hour")
_add("speed", 0.514444, "knot", "knots", "kn")
_add("time", 1, "s", "sec", "secs", "second", "seconds")
_add("time", 1e-3, "ms", "millisecond", "milliseconds")
_add("time", 60, "min", "mins", "minute", "minutes")
_add("time", 3600, "h", "hr", "hrs", "hour", "hours")
_add("time", 86400, "d", "day", "days")
_add("time", 604800, "wk", "week", "weeks")
_add("time", 31557600, "yr", "year", "years")
_add("data", 1, "b", "byte", "bytes")
_add("data", 0.125, "bit", "bits")
_add("data", 1e3, "kb", "kilobyte", "kilobytes")
_add("data", 1e6, "mb", "megabyte", "megabytes")
_add("data", 1e9, "gb", "gigabyte", "gigabytes")
_add("data", 1e12, "tb", "terabyte", "terabytes")
_add("data", 1024, "kib", "kibibyte", "kibibytes")
_add("data", 1024**2, "mib", "mebibyte", "mebibytes")
_add("data", 1024**3, "gib", "gibibyte", "gibibytes")
_add("data", 1024**4, "tib", "tebibyte", "tebibytes")
_TEMPERATURE = {
    "c": "C", "°c": "C", "celsius": "C", "centigrade": "C",
    "f": "F", "°f": "F", "fahrenheit": "F",
    "k": "K", "kelvin": "K",
}


def _to_kelvin(value: float, unit: str) -> float:
    return {"C": value + 273.15, "F": (value - 32) * 5 / 9 + 273.15, "K": value}[unit]


def _from_kelvin(value: float, unit: str) -> float:
    return {"C": value - 273.15, "F": (value - 273.15) * 9 / 5 + 32, "K": value}[unit]


def convert(value: float, from_unit: str, to_unit: str) -> float:
    src, dst = from_unit.strip().lower(), to_unit.strip().lower()
    if src in _TEMPERATURE or dst in _TEMPERATURE:
        if src not in _TEMPERATURE or dst not in _TEMPERATURE:
            raise ToolError("Temperature converts only between C, F and K.")
        return _from_kelvin(_to_kelvin(value, _TEMPERATURE[src]), _TEMPERATURE[dst])
    if src not in _UNITS:
        raise ToolError(f"Unknown unit '{from_unit}'.")
    if dst not in _UNITS:
        raise ToolError(f"Unknown unit '{to_unit}'.")
    (cat_a, fa), (cat_b, fb) = _UNITS[src], _UNITS[dst]
    if cat_a != cat_b:
        raise ToolError(f"Can't convert {cat_a} ('{from_unit}') to {cat_b} ('{to_unit}').")
    return value * fa / fb


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="calculate",
        description=(
            "Evaluate a maths expression exactly instead of doing arithmetic in your head. Supports + - * / // % ** "
            "(or ^), brackets, percentages like '18% of 2500' (a bare '18%' means 0.18), and functions sqrt, cbrt, log(x, base), "
            "ln, log10, exp, sin/cos/tan (radians), round(x, n), floor, ceil, factorial, gcd, lcm, min, max, plus "
            f"constants pi and e. {SKILL.cost_text}"
        ),
    )
    async def calculate(expression: str) -> str:
        user = SKILL.require_user(get_current_user)
        result = evaluate(expression)
        footer = await SKILL.charge(deduct_credits, user)
        return f"{expression.strip()} = **{_format(result)}**{footer}"

    @mcp.tool(
        name="convert_units",
        description=(
            "Convert a value between units of length (m, km, ft, mi...), weight (kg, lb, oz, tola, quintal), area "
            "(sq ft, sq m, acre, hectare, gaj), volume (l, ml, gallon, cup), speed (km/h, mph, knots), time, data "
            f"size (MB, GB, GiB) and temperature (C, F, K). {SKILL.cost_text}"
        ),
    )
    async def convert_units(value: float, from_unit: str, to_unit: str) -> str:
        user = SKILL.require_user(get_current_user)
        if not math.isfinite(value):
            raise ToolError("value must be a finite number.")
        result = convert(value, from_unit, to_unit)
        footer = await SKILL.charge(deduct_credits, user)
        return f"{_format(value)} {from_unit.strip()} = **{_format(result)} {to_unit.strip()}**{footer}"
