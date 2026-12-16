"""Runs a Power Automate definition in memory, for the tests.

Covers what week-ahead.flow.json uses and refuses everything else, so a new
expression or action type fails here instead of in the real environment. The
connectors are the caller's: `connector(operation, parameters)` returns a body or
raises `ConnectorError`. Strings are counted in UTF-16 units, as Power Automate does.

What this cannot show: that Power Automate accepts the definition, or that a
connector answers the way the caller says it does.
"""

import base64
import json
import re
from datetime import datetime, timezone

_TOKEN = re.compile(r"\s*(?:(?P<string>'(?:[^']|'')*')|(?P<number>-?\d+)|(?P<name>[A-Za-z_]\w*)"
                    r"|(?P<op>\?\[|[\[\](),]))")


class ConnectorError(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


class RunFailed(Exception):
    pass


def _units(text):
    return text.encode("utf-16-le", "surrogatepass")


def _length(value):
    return len(_units(value)) // 2 if isinstance(value, str) else len(value)


def _substring(text, start, count):
    units = _units(text)
    if start < 0 or count < 0 or 2 * (start + count) > len(units):
        raise RunFailed(f"substring({start}, {count}) is outside the text")
    return units[2 * start:2 * (start + count)].decode("utf-16-le", "replace")


def _union(lists):
    """Every different item once, in order; Power Automate takes the last copy's place as the first's."""
    out = []
    for items in lists:
        out += [item for item in items if item not in out]
    return out


class Simulator:
    def __init__(self, definition, connector, now):
        self.definition, self.connector, self.now = definition, connector, now
        self.variables, self.results, self.items, self.log = {}, {}, {}, []

    # ------------------------------------------------------------ expressions
    def value(self, node, item=None):
        if isinstance(node, dict):
            return {k: self.value(v, item) for k, v in node.items()}
        if isinstance(node, list):
            return [self.value(v, item) for v in node]
        if not isinstance(node, str) or not node.startswith("@"):
            return node
        tokens = []
        text, at = node[1:], 0
        while at < len(text):
            match = _TOKEN.match(text, at)
            if not match:
                raise RunFailed(f"cannot read {text[at:]!r} in {node!r}")
            tokens.append((match.lastgroup, match.group(match.lastgroup)))
            at = match.end()
        result, rest = self._term(tokens, item)
        if rest:
            raise RunFailed(f"left over in {node!r}: {rest}")
        return result

    def _term(self, tokens, item):
        (kind, text), tokens = tokens[0], tokens[1:]
        if kind == "string":
            result = text[1:-1].replace("''", "'")
        elif kind == "number":
            result = int(text)
        elif kind == "name" and tokens and tokens[0] == ("op", "("):
            tokens, arguments = tokens[1:], []
            while tokens[0] != ("op", ")"):
                argument, tokens = self._term(tokens, item)
                arguments.append(argument)
                if tokens[0] == ("op", ","):
                    tokens = tokens[1:]
            tokens = tokens[1:]
            result = self._call(text, arguments, item)
        elif kind == "name" and text in ("true", "false", "null"):
            result = {"true": True, "false": False, "null": None}[text]
        else:
            raise RunFailed(f"unexpected {text!r}")
        while tokens and tokens[0] == ("op", "?["):
            key, tokens = self._term(tokens[1:], item)
            if tokens[0] != ("op", "]"):
                raise RunFailed("missing ]")
            tokens = tokens[1:]
            result = None if result is None else result.get(key)
        return result, tokens

    def _call(self, name, a, item):
        simple = {
            "add": lambda: a[0] + a[1], "sub": lambda: a[0] - a[1], "min": lambda: min(a),
            "length": lambda: _length(a[0]), "and": lambda: all(a), "or": lambda: any(a), "not": lambda: not a[0],
            "equals": lambda: a[0] == a[1], "greater": lambda: a[0] > a[1],
            "greaterOrEquals": lambda: a[0] >= a[1], "lessOrEquals": lambda: a[0] <= a[1],
            "concat": lambda: "".join(a), "join": lambda: a[1].join(a[0]),
            "toLower": lambda: a[0].lower(), "startsWith": lambda: a[0].lower().startswith(a[1].lower()),
            "endsWith": lambda: a[0].lower().endswith(a[1].lower()), "contains": lambda: a[1] in a[0],
            "substring": lambda: _substring(*a), "int": lambda: int(a[0]), "string": lambda: a[0] if isinstance(a[0], str) else json.dumps(a[0], ensure_ascii=False),
            "json": lambda: json.loads(a[0]), "createArray": lambda: list(a), "union": lambda: _union(a),
            "sort": lambda: sorted(a[0], key=lambda entry: entry[a[1]]), "last": lambda: a[0][-1] if a[0] else None,
            "base64ToString": lambda: base64.b64decode(a[0]).decode("utf-8"),
            "utcNow": lambda: self.now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "0Z",
            "variables": lambda: self.variables[a[0]], "item": lambda: item, "items": lambda: self.items[a[0]],
            "outputs": lambda: self._result(a[0])["outputs"], "body": lambda: self._result(a[0]).get("body"),
        }
        if name not in simple:
            raise RunFailed(f"function {name} is not simulated")
        return simple[name]()

    def _result(self, name):
        if name not in self.results:
            raise RunFailed(f"{name} has not run")
        return self.results[name]

    # ------------------------------------------------------------ actions
    def run(self):
        self._scope(self.definition["definition"]["actions"])
        return self

    def _scope(self, actions):
        status, waiting = {}, dict(actions)
        while waiting:
            ready = [n for n, a in waiting.items() if set(a.get("runAfter", {})) <= set(status)]
            if not ready:
                raise RunFailed(f"actions wait for each other: {sorted(waiting)}")
            for name in ready:
                action = waiting.pop(name)
                if all(status[p] in states for p, states in action.get("runAfter", {}).items()):
                    status[name] = self._action(name, action)
                else:
                    status[name] = "Skipped"
        handled = {p for a in actions.values() for p, states in a.get("runAfter", {}).items() if "Failed" in states}
        failed = [n for n, s in status.items() if s == "Failed" and n not in handled]
        if failed:
            raise RunFailed(f"{failed[0]}: {self.results.get(failed[0])}")

    def _test(self, expression):
        (group, tests), = expression.items()
        outcomes = []
        for test in tests:
            (operator, sides), = test.items()
            left, right = self.value(sides)
            outcomes.append({"equals": left == right, "greater": operator == "greater" and left > right}[operator])
        return {"and": all, "or": any}[group](outcomes)

    def _action(self, name, action):
        kind, inputs = action["type"], action.get("inputs")
        self.log.append(name)
        if kind == "OpenApiConnection":
            try:
                body = self.connector(inputs["host"]["operationId"], self.value(inputs["parameters"]))
            except ConnectorError as error:
                self.results[name] = {"outputs": {"statusCode": error.status}, "error": str(error)}
                return "Failed"
            self.results[name] = {"outputs": {"statusCode": 200, "body": body}, "body": body}
        elif kind == "Compose":
            self.results[name] = {"outputs": self.value(inputs)}
        elif kind == "Query":
            kept = [i for i in self.value(inputs["from"]) if self.value(inputs["where"], i)]
            self.results[name] = {"outputs": {"body": kept}, "body": kept}
        elif kind == "Select":
            chosen = [self.value(inputs["select"], i) for i in self.value(inputs["from"])]
            self.results[name] = {"outputs": {"body": chosen}, "body": chosen}
        elif kind == "AppendToStringVariable":
            self.variables[inputs["name"]] += self.value(inputs["value"])
        elif kind == "InitializeVariable":
            for variable in inputs["variables"]:
                self.variables[variable["name"]] = self.value(variable["value"])
        elif kind == "SetVariable":
            self.variables[inputs["name"]] = self.value(inputs["value"])
        elif kind == "IncrementVariable":
            self.variables[inputs["name"]] += self.value(inputs["value"])
        elif kind == "AppendToArrayVariable":
            self.variables[inputs["name"]] = self.variables[inputs["name"]] + [self.value(inputs["value"])]
        elif kind == "If":
            self._scope(action["actions"] if self._test(action["expression"]) else action["else"]["actions"])
        elif kind == "Foreach":
            if action.get("runtimeConfiguration", {}).get("concurrency", {}).get("repetitions") != 1:
                raise RunFailed(f"{name}: a loop that writes variables must run one item at a time")
            for item in self.value(action["foreach"]):
                self.items[name] = item
                self._scope(action["actions"])
        elif kind == "Until":
            for _ in range(action["limit"]["count"]):
                self._scope(action["actions"])
                if self.value(action["expression"]):
                    break
        else:
            raise RunFailed(f"action type {kind} is not simulated")
        return "Succeeded"
