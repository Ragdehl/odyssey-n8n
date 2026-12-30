"""Iris declarative visuals: the technical shape a page can draw (Quirón v1, 28/12/2026).

A visual is data, never code: SVG primitives from a closed list, optional controls (slider,
toggle, select, buttons) and derived values written in a small closed expression grammar. This
module only checks that a spec can be drawn safely (shape, limits, known names, no cycles); it does
not judge what the picture means. ``odyssey_web/visual.js`` draws the same spec with the same rules.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

MAX_PARAMS = 8
MAX_DERIVED = 16
MAX_ELEMENTS = 300
MAX_DEPTH = 4
MAX_EXPR = 240
MAX_EXPR_NODES = 120
MAX_TEXT = 300
MAX_POINTS = 200
MAX_OPTIONS = 8
ELEMENT_TYPES = frozenset(
    {"rect", "circle", "ellipse", "line", "polyline", "path", "text", "g", "arrow"}
)
FUNCTIONS = {
    "min": (2, 2),
    "max": (2, 2),
    "abs": (1, 1),
    "exp": (1, 1),
    "log": (1, 1),
    "sqrt": (1, 1),
    "tanh": (1, 1),
    "sigmoid": (1, 1),
    "sin": (1, 1),
    "cos": (1, 1),
    "round": (1, 2),
    "clamp": (3, 3),
    "if": (3, 3),
}
NUMERIC = frozenset(
    {
        "x", "y", "width", "height", "rx", "ry", "cx", "cy", "r", "x1", "y1", "x2", "y2",
        "stroke_width", "opacity", "font_size", "rotate", "dx", "dy",
    }
)  # fmt: skip
COLOR_KEYS = frozenset({"fill", "stroke"})
OTHER_KEYS = frozenset(
    {
        "type", "id", "text", "points", "d", "anchor", "dash", "children", "visible", "label",
        "action", "font_weight",
    }
)  # fmt: skip
# Who made a visual: Core sets it (Iris's generated visuals, or the person's own); never the model.
ORIGINS = frozenset({"iris", "person"})
_HEX = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
# ``auto``: a colour that contrasts with what is painted behind (text); ``ink`` elsewhere.
_COLOR = re.compile(
    r"^(#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}|none|currentColor|accent|muted|ink|paper|auto)$"
)
_PATH = re.compile(r"^[MLHVCSQTAZmlhvcsqtaz0-9 ,.\-eE]{1,4000}$")
_ID = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_TOKEN = re.compile(
    r"\s*(?:(?P<num>\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)|(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<op>&&|\|\||<=|>=|==|!=|[-+*/^(),<>!]))"
)
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]{0,31})(?::\.(\d)f|:label)?\}")


class VisualSpecError(ValueError):
    """A spec outside the drawable shape."""


@dataclass
class CheckResult:
    ok: bool
    spec: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)
    # With ``lenient``: why each undrawable element was left out (the rest is drawn).
    dropped: list[str] = field(default_factory=list)


# Expressions -------------------------------------------------------------------------------


def tokenize(expr: str) -> list[tuple[str, str]]:
    if not isinstance(expr, str) or not expr.strip() or len(expr) > MAX_EXPR:
        raise VisualSpecError("expression is empty or too long")
    tokens: list[tuple[str, str]] = []
    position = 0
    while position < len(expr):
        if expr[position:].strip() == "":
            break
        match = _TOKEN.match(expr, position)
        if match is None or match.end() == position:
            raise VisualSpecError(f"unexpected character in expression: {expr[position:][:10]!r}")
        kind = match.lastgroup or ""
        tokens.append((kind, match.group(kind)))
        position = match.end()
    return tokens


class _Parser:
    """Precedence climbing over the closed grammar; returns a nested tuple AST."""

    _BINARY = {
        "||": 1, "&&": 2, "==": 3, "!=": 3, "<": 4, "<=": 4, ">": 4, ">=": 4,
        "+": 5, "-": 5, "*": 6, "/": 6, "^": 8,
    }  # fmt: skip

    def __init__(self, tokens: list[tuple[str, str]]) -> None:
        self.tokens = tokens
        self.index = 0
        self.nodes = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise VisualSpecError("expression ends too early")
        self.index += 1
        return token

    def node(self, value: tuple[Any, ...]) -> tuple[Any, ...]:
        self.nodes += 1
        if self.nodes > MAX_EXPR_NODES:
            raise VisualSpecError("expression is too large")
        return value

    def parse(self) -> tuple[Any, ...]:
        tree = self.binary(0)
        if self.peek() is not None:
            raise VisualSpecError("unexpected token after expression")
        return tree

    def binary(self, minimum: int) -> tuple[Any, ...]:
        left = self.unary()
        while True:
            token = self.peek()
            if token is None or token[0] != "op" or token[1] not in self._BINARY:
                return left
            precedence = self._BINARY[token[1]]
            if precedence < minimum:
                return left
            self.take()
            right = self.binary(precedence + (0 if token[1] == "^" else 1))
            left = self.node(("bin", token[1], left, right))

    def unary(self) -> tuple[Any, ...]:
        token = self.peek()
        if token is not None and token[0] == "op" and token[1] in {"-", "!", "+"}:
            self.take()
            return self.node(("un", token[1], self.unary()))
        return self.primary()

    def primary(self) -> tuple[Any, ...]:
        kind, value = self.take()
        if kind == "num":
            return self.node(("num", float(value)))
        if kind == "name":
            nxt = self.peek()
            if nxt == ("op", "("):
                if value not in FUNCTIONS:
                    raise VisualSpecError(f"unknown function {value}")
                self.take()
                args: list[tuple[Any, ...]] = []
                if self.peek() != ("op", ")"):
                    args.append(self.binary(0))
                    while self.peek() == ("op", ","):
                        self.take()
                        args.append(self.binary(0))
                if self.take() != ("op", ")"):
                    raise VisualSpecError("missing closing parenthesis")
                low, high = FUNCTIONS[value]
                if not low <= len(args) <= high:
                    raise VisualSpecError(f"{value} takes {low}–{high} arguments")
                return self.node(("call", value, tuple(args)))
            if value in {"pi", "e"}:
                return self.node(("num", math.pi if value == "pi" else math.e))
            return self.node(("var", value))
        if (kind, value) == ("op", "("):
            inner = self.binary(0)
            if self.take() != ("op", ")"):
                raise VisualSpecError("missing closing parenthesis")
            return inner
        raise VisualSpecError(f"unexpected token {value!r}")


def parse_expression(expr: str) -> tuple[Any, ...]:
    return _Parser(tokenize(expr)).parse()


def names_in(tree: tuple[Any, ...]) -> set[str]:
    if tree[0] == "var":
        return {tree[1]}
    if tree[0] == "num":
        return set()
    if tree[0] == "un":
        return names_in(tree[2])
    if tree[0] == "bin":
        return names_in(tree[2]) | names_in(tree[3])
    return set().union(*(names_in(arg) for arg in tree[2]))


ROUND_DIGITS = 15


def round_half_away(value: float, digits: float = 0) -> float:
    """``round`` of the visual grammar, the same in visual.js (contract 28/12/2026).

    Half away from zero on the IEEE double ``value * 10**d``, ``d`` truncated to an integer in
    [-15, 15]: round(2.5) = 3, round(-1.5) = -2, round(1.25, 1) = 1.3. Both languages run the
    same double operations (multiply, add 0.5, floor, divide), so they agree bit for bit; a
    value whose double sits just below a half (1.005 is 1.00499…) rounds down in both.
    """
    places = max(-ROUND_DIGITS, min(ROUND_DIGITS, math.trunc(digits)))
    factor = 10.0**places
    scaled = value * factor
    if not math.isfinite(scaled):
        return 0.0
    rounded = math.copysign(math.floor(abs(scaled) + 0.5), scaled) / factor
    return rounded if math.isfinite(rounded) else 0.0


def evaluate(tree: tuple[Any, ...], values: Mapping[str, float]) -> float:
    """Reference evaluation, the same contract as visual.js; non-finite results become 0.

    Arithmetic, comparisons and ``round`` agree with the page exactly; ``exp``, ``log``,
    ``sqrt``, ``tanh``, ``sigmoid``, ``sin``, ``cos`` and ``^`` with a fractional exponent use
    each platform's math library and may differ in the last bits (parity suite: 1e-12).
    """
    kind = tree[0]
    if kind == "num":
        return tree[1] if math.isfinite(tree[1]) else 0.0
    if kind == "var":
        return float(values.get(tree[1], 0.0))
    if kind == "un":
        value = evaluate(tree[2], values)
        if tree[1] == "-":
            return -value
        if tree[1] == "!":
            return 0.0 if value else 1.0
        return value
    if kind == "bin":
        a, b = evaluate(tree[2], values), evaluate(tree[3], values)
        op = tree[1]
        try:
            result = {
                "+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
                "/": lambda: a / b if b else 0.0, "^": lambda: a**b,
                "<": lambda: float(a < b), "<=": lambda: float(a <= b), ">": lambda: float(a > b),
                ">=": lambda: float(a >= b), "==": lambda: float(a == b),
                "!=": lambda: float(a != b), "&&": lambda: float(bool(a) and bool(b)),
                "||": lambda: float(bool(a) or bool(b)),
            }[op]()  # fmt: skip
        except (OverflowError, ValueError, ZeroDivisionError):
            return 0.0
        return result if isinstance(result, float) and math.isfinite(result) else 0.0
    args = [evaluate(arg, values) for arg in tree[2]]
    name = tree[1]
    try:
        result = {
            "min": lambda: min(args), "max": lambda: max(args), "abs": lambda: abs(args[0]),
            "exp": lambda: math.exp(min(args[0], 700)),
            "log": lambda: math.log(args[0]) if args[0] > 0 else 0.0,
            "sqrt": lambda: math.sqrt(args[0]) if args[0] >= 0 else 0.0,
            "tanh": lambda: math.tanh(args[0]),
            "sigmoid": lambda: 1 / (1 + math.exp(-max(min(args[0], 700), -700))),
            "sin": lambda: math.sin(args[0]), "cos": lambda: math.cos(args[0]),
            "round": lambda: round_half_away(args[0], args[1] if len(args) > 1 else 0),
            "clamp": lambda: min(max(args[0], args[1]), args[2]),
            "if": lambda: args[1] if args[0] else args[2],
        }[name]()  # fmt: skip
    except (OverflowError, ValueError):
        return 0.0
    return float(result) if math.isfinite(result) else 0.0


# Spec --------------------------------------------------------------------------------------


def _number(value: Any, label: str, low: float = -1e6, high: float = 1e6) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise VisualSpecError(f"{label} must be a number")
    if not low <= value <= high:
        raise VisualSpecError(f"{label} is out of range")
    return float(value)


def _label(value: Any, label: str, limit: int = 80) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise VisualSpecError(f"{label} must be text of at most {limit} characters")
    return value


def _check_param(param: Any, seen: set[str]) -> dict[str, Any]:
    if not isinstance(param, Mapping):
        raise VisualSpecError("param must be an object")
    pid = param.get("id")
    if not isinstance(pid, str) or not _ID.match(pid) or pid in seen:
        raise VisualSpecError("param id is invalid or repeated")
    kind = param.get("kind")
    out: dict[str, Any] = {
        "id": pid,
        "kind": kind,
        "label": _label(param.get("label", pid), "label"),
    }
    if kind == "slider":
        low, high = _number(param.get("min"), "min"), _number(param.get("max"), "max")
        step = _number(param.get("step", (high - low) / 100 or 1), "step", 1e-9, 1e6)
        if high <= low:
            raise VisualSpecError("slider max must exceed min")
        value = _number(param.get("value", low), "value", low, high)
        out.update(min=low, max=high, step=step, value=value)
    elif kind == "toggle":
        out["value"] = bool(param.get("value", False))
    elif kind in {"select", "buttons"} or (kind == "state" and "options" in param):
        options = param.get("options")
        if not isinstance(options, list) or not 1 <= len(options) <= MAX_OPTIONS:
            raise VisualSpecError("options must be a list of 1–8 items")
        cleaned = []
        for option in options:
            if not isinstance(option, Mapping):
                raise VisualSpecError("option must be an object")
            cleaned.append(
                {"value": _number(option.get("value"), "option value"),
                 "label": _label(option.get("label", str(option.get("value"))), "option label")}
            )  # fmt: skip
        values = [option["value"] for option in cleaned]
        value = _number(param.get("value", values[0]), "value")
        if value not in values:
            raise VisualSpecError("value must be one of the options")
        out.update(options=cleaned, value=value)
    elif kind == "state":
        # A value with no control of its own: elements with an ``action`` change it (mock-ups).
        out["value"] = _number(param.get("value", 0), "value")
    else:
        raise VisualSpecError("param kind must be slider, toggle, select, buttons or state")
    seen.add(pid)
    return out


def _check_value(value: Any, key: str, names: set[str]) -> Any:
    if isinstance(value, Mapping):
        if set(value) == {"bind"} and value["bind"] in names:
            return {"bind": value["bind"]}
        if set(value) == {"expr"}:
            unknown = names_in(parse_expression(value["expr"])) - names
            if unknown:
                raise VisualSpecError(f"unknown names in {key}: {sorted(unknown)}")
            return {"expr": value["expr"]}
        if key in COLOR_KEYS and set(value) == {"mix", "t"}:
            # A colour between two hex colours, at t in [0, 1] (clamped) from an expression.
            pair = value["mix"]
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(isinstance(c, str) and _HEX.match(c) for c in pair)
            ):
                raise VisualSpecError(f"{key} mix needs two hex colours")
            unknown = names_in(parse_expression(value["t"])) - names
            if unknown:
                raise VisualSpecError(f"unknown names in {key}: {sorted(unknown)}")
            return {"mix": list(pair), "t": value["t"]}
        if key in COLOR_KEYS and set(value) == {"when", "then", "else"}:
            unknown = names_in(parse_expression(value["when"])) - names
            if unknown or not all(
                isinstance(value[k], str) and _COLOR.match(value[k]) for k in ("then", "else")
            ):
                raise VisualSpecError(f"{key} condition is invalid")
            return dict(value)
        raise VisualSpecError(f"{key} binding is invalid")
    if key in COLOR_KEYS:
        if not isinstance(value, str) or not _COLOR.match(value):
            raise VisualSpecError(f"{key} must be a hex colour, none or a theme colour")
        return value
    return _number(value, key)


FONT_WEIGHTS = ("normal", "bold", "100", "200", "300", "400", "500", "600", "700", "800", "900")


def _font_weight(value: Any) -> str:
    """normal, bold or a CSS weight 100–900 (as a number or text)."""
    if isinstance(value, int | float) and not isinstance(value, bool) and value == int(value):
        value = str(int(value))
    if value not in FONT_WEIGHTS:
        raise VisualSpecError("font_weight must be normal, bold or 100–900")
    return value


def _check_action(action: Any, params: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Clicking the element sets a control's value (or flips a toggle): state, never code."""
    if not isinstance(action, Mapping):
        raise VisualSpecError("action must be an object")
    if set(action) == {"toggle"} and action["toggle"] in params:
        return {"toggle": action["toggle"]}
    if set(action) == {"set", "value"} and action["set"] in params:
        param = params[action["set"]]
        value = _number(action["value"], "action value")
        if param["kind"] == "slider" and not param["min"] <= value <= param["max"]:
            raise VisualSpecError("action value is outside the slider")
        if "options" in param and value not in [o["value"] for o in param["options"]]:
            raise VisualSpecError("action value must be one of the options")
        return {"set": action["set"], "value": value}
    raise VisualSpecError("action is {set, value} or {toggle} on a control")


def _check_element(
    element: Any,
    names: set[str],
    depth: int,
    count: list[int],
    params: Mapping[str, Mapping[str, Any]] | None = None,
    dropped: list[str] | None = None,
) -> dict[str, Any] | None:
    params = params or {}
    count[0] += 1
    if count[0] > MAX_ELEMENTS:
        raise VisualSpecError("too many elements")
    if not isinstance(element, Mapping) or element.get("type") not in ELEMENT_TYPES:
        raise VisualSpecError("element type is not drawable")
    unknown = set(element) - NUMERIC - COLOR_KEYS - OTHER_KEYS
    if unknown:
        raise VisualSpecError(f"element has unsupported keys: {sorted(unknown)}")
    out: dict[str, Any] = {"type": element["type"]}
    for key, value in element.items():
        if key in NUMERIC or key in COLOR_KEYS:
            out[key] = _check_value(value, key, names)
    if "text" in element:
        text = _label(element["text"], "text", MAX_TEXT)
        for match in _PLACEHOLDER.finditer(text):
            if match.group(1) not in names:
                raise VisualSpecError(f"text uses unknown value {match.group(1)}")
            if match.group(0).endswith(":label}") and "options" not in params.get(
                match.group(1), {}
            ):
                raise VisualSpecError(f"{match.group(1)} has no option labels")
        out["text"] = text
    if "label" in element:
        out["label"] = _label(element["label"], "label", MAX_TEXT)
    if "points" in element:
        points = element["points"]
        if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
            raise VisualSpecError("points must list 2–200 pairs")
        out["points"] = [
            [_check_value(p[0], "x", names), _check_value(p[1], "y", names)]
            for p in points
            if isinstance(p, list) and len(p) == 2
        ]
        if len(out["points"]) != len(points):
            raise VisualSpecError("each point is a pair")
    if "d" in element:
        if not isinstance(element["d"], str) or not _PATH.match(element["d"]):
            raise VisualSpecError("path data must use path commands and numbers only")
        out["d"] = element["d"]
    if "anchor" in element:
        if element["anchor"] not in {"start", "middle", "end"}:
            raise VisualSpecError("anchor must be start, middle or end")
        out["anchor"] = element["anchor"]
    if "dash" in element:
        if not isinstance(element["dash"], bool):
            raise VisualSpecError("dash must be true or false")
        out["dash"] = element["dash"]
    if "visible" in element:
        unknown_names = names_in(parse_expression(element["visible"])) - names
        if unknown_names:
            raise VisualSpecError("visible uses unknown values")
        out["visible"] = element["visible"]
    if "id" in element:
        out["id"] = _label(element["id"], "id", 40)
    if "font_weight" in element:
        out["font_weight"] = _font_weight(element["font_weight"])
    if "action" in element:
        out["action"] = _check_action(element["action"], params)
    if element["type"] == "g":
        if depth >= MAX_DEPTH:
            raise VisualSpecError("groups are nested too deeply")
        children = element.get("children")
        if not isinstance(children, list):
            raise VisualSpecError("a group lists its children")
        out["children"] = _check_children(children, names, depth + 1, count, params, dropped)
    elif "children" in element:
        raise VisualSpecError("only groups have children")
    return out


def _check_children(
    children: list[Any],
    names: set[str],
    depth: int,
    count: list[int],
    params: Mapping[str, Mapping[str, Any]],
    dropped: list[str] | None,
) -> list[dict[str, Any]]:
    out = []
    for child in children:
        if dropped is None:
            out.append(_check_element(child, names, depth, count, params, dropped))
            continue
        try:
            out.append(_check_element(child, names, depth, count, params, dropped))
        except VisualSpecError as error:
            if count[0] > MAX_ELEMENTS:
                raise
            dropped.append(str(error))
    return out


def check(spec: Any, *, lenient: bool = False) -> CheckResult:
    """Return the cleaned spec when it can be drawn, else the first technical reason.

    ``lenient`` (a generated visual): an element that cannot be drawn is left out and its reason
    kept in ``dropped``, as the page already skips it; controls, values and the frame stay strict.
    """
    dropped: list[str] | None = [] if lenient else None
    try:
        cleaned = _check(spec, dropped)
        return CheckResult(True, cleaned, dropped=list(dropped or ()))
    except VisualSpecError as error:
        return CheckResult(False, None, [str(error)])
    except RecursionError:
        return CheckResult(False, None, ["spec is nested too deeply"])


def _check(spec: Any, dropped: list[str] | None = None) -> dict[str, Any]:
    if not isinstance(spec, Mapping):
        raise VisualSpecError("spec must be an object")
    allowed = {
        "version", "title", "description", "viewBox", "params", "derived", "elements", "origin",
    }  # fmt: skip
    if set(spec) - allowed:
        raise VisualSpecError(f"spec has unsupported keys: {sorted(set(spec) - allowed)}")
    view = spec.get("viewBox", [0, 0, 400, 240])
    if not isinstance(view, list) or len(view) != 4:
        raise VisualSpecError("viewBox is four numbers")
    view = [_number(v, "viewBox") for v in view]
    if not (0 < view[2] <= 4000 and 0 < view[3] <= 4000):
        raise VisualSpecError("viewBox size is out of range")
    params_in = spec.get("params", [])
    derived_in = spec.get("derived", [])
    if not isinstance(params_in, list) or len(params_in) > MAX_PARAMS:
        raise VisualSpecError("at most 8 controls")
    if not isinstance(derived_in, list) or len(derived_in) > MAX_DERIVED:
        raise VisualSpecError("at most 16 derived values")
    seen: set[str] = set()
    params = [_check_param(param, seen) for param in params_in]
    derived: list[dict[str, str]] = []
    deps: dict[str, set[str]] = {}
    for item in derived_in:
        if not isinstance(item, Mapping) or set(item) != {"id", "expr"}:
            raise VisualSpecError("derived value is {id, expr}")
        did = item["id"]
        if not isinstance(did, str) or not _ID.match(did) or did in seen:
            raise VisualSpecError("derived id is invalid or repeated")
        seen.add(did)
        deps[did] = names_in(parse_expression(item["expr"]))
        derived.append({"id": did, "expr": item["expr"]})
    for did, used in deps.items():
        if used - seen:
            raise VisualSpecError(f"{did} uses unknown values {sorted(used - seen)}")
    _check_acyclic(deps)
    elements_in = spec.get("elements")
    if not isinstance(elements_in, list) or not elements_in:
        raise VisualSpecError("a visual has elements")
    count = [0]
    by_id = {param["id"]: param for param in params}
    elements = _check_children(elements_in, seen, 0, count, by_id, dropped)
    if not elements:
        raise VisualSpecError("no element of this visual can be drawn")
    origin = spec.get("origin")
    if origin is not None and origin not in ORIGINS:
        raise VisualSpecError("origin is iris or person")
    return {
        **({"origin": origin} if origin else {}),
        "version": 1,
        "title": _label(spec.get("title", ""), "title", 200),
        "description": _label(spec.get("description", ""), "description", 1000),
        "viewBox": view,
        "params": params,
        "derived": derived,
        "elements": elements,
    }


def _check_acyclic(deps: Mapping[str, set[str]]) -> None:
    state: dict[str, int] = {}

    def visit(name: str) -> None:
        if state.get(name) == 1:
            raise VisualSpecError("derived values depend on each other in a cycle")
        if state.get(name) == 2 or name not in deps:
            return
        state[name] = 1
        for used in deps[name]:
            visit(used)
        state[name] = 2

    for name in deps:
        visit(name)


def derived_order(spec: Mapping[str, Any]) -> list[str]:
    """Derived ids in an order where each comes after what it uses."""
    deps = {item["id"]: names_in(parse_expression(item["expr"])) for item in spec["derived"]}
    order: list[str] = []

    def visit(name: str) -> None:
        if name in order or name not in deps:
            return
        for used in deps[name]:
            visit(used)
        order.append(name)

    for name in deps:
        visit(name)
    return order


def values_for(
    spec: Mapping[str, Any], overrides: Mapping[str, float] | None = None
) -> dict[str, float]:
    """Control values (with overrides) and every derived value, as the page computes them."""
    values: dict[str, float] = {param["id"]: float(param["value"]) for param in spec["params"]}
    values.update({k: float(v) for k, v in (overrides or {}).items() if k in values})
    trees = {item["id"]: parse_expression(item["expr"]) for item in spec["derived"]}
    for name in derived_order(spec):
        values[name] = evaluate(trees[name], values)
    return values
