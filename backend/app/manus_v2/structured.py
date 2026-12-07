import json

from jsonschema import Draft202012Validator, SchemaError

from ..model_budget import ModelBudgetExceeded
from .common import invalid, obj

TYPES = {"string", "number", "integer", "boolean", "null", "object", "array"}
KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum",
            "description", "anyOf", "$ref", "$defs"}


def schema(data, fallback=None):
    shape = obj(data, "structured_output_schema", fallback)
    if shape is fallback or shape is None:
        return shape

    def check(node, depth=0):
        if not isinstance(node, dict) or node.keys() - KEYWORDS:
            invalid("Unsupported structured output schema keyword")
        kind = node.get("type")
        if "$ref" in node:
            ref = node["$ref"]
            if not ref.startswith("#/"):
                invalid("Only local structured output schema references are supported")
        elif "anyOf" not in node and not kind:
            invalid("Structured output schema nodes require type, anyOf or $ref")
        if isinstance(kind, list) and (len(kind) != 2 or "null" not in kind or set(kind) - TYPES):
            invalid("Structured output type arrays must contain a type and null")
        if kind in ("object", "array") or isinstance(kind, list) and ("object" in kind or "array" in kind):
            depth += 1
            if depth > 5:
                invalid("Structured output schema may nest up to five objects or arrays")
        if kind == "object" or isinstance(kind, list) and "object" in kind:
            props = node.get("properties", {})
            if node.get("additionalProperties") is not False or set(node.get("required", [])) != props.keys():
                invalid("Object schemas must require all properties and forbid additional properties")
        if (kind == "array" or isinstance(kind, list) and "array" in kind) and "items" not in node:
            invalid("Array schemas require items")
        for child in [*node.get("properties", {}).values(),
                      *node.get("anyOf", []), *([node["items"]] if "items" in node else [])]:
            check(child, depth)
        for definition in node.get("$defs", {}).values():
            check(definition)

    try:
        Draft202012Validator.check_schema(shape)
        if shape.get("type") != "object":
            invalid("structured_output_schema must describe an object")
        check(shape)
        if not Draft202012Validator(shape).is_valid(zero_value(shape, shape)):
            invalid("Structured output schema must have a valid default value")
    except (SchemaError, RecursionError, KeyError, ValueError, TypeError):
        invalid("Invalid structured_output_schema")
    return shape


def zero_value(node, root, seen=()):
    if "enum" in node:
        return node["enum"][0]
    if "$ref" in node:
        pointer = node["$ref"]
        if pointer in seen:
            raise ValueError("Recursive schema has no default value")
        target = root
        for part in pointer[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        return zero_value(target, root, (*seen, pointer))
    if "anyOf" in node:
        for alternative in sorted(node["anyOf"], key=lambda child: child.get("type") != "null"):
            try:
                return zero_value(alternative, root, seen)
            except ValueError:
                continue
        raise ValueError("Union has no default value")
    kind = node.get("type")
    if kind == "object":
        return {key: zero_value(child, root, seen) for key, child in node.get("properties", {}).items()}
    if isinstance(kind, list) and "null" in kind:
        return None
    return {"array": [], "string": "", "integer": 0, "number": 0, "boolean": False, "null": None}[kind]


async def extract(llm, summary, shape):
    try:
        value = await llm.json([
            {"role": "system", "content": "Extract a JSON object from the result using this schema: "
                                          + json.dumps(shape, ensure_ascii=False)},
            {"role": "user", "content": summary}])
        if Draft202012Validator(shape).is_valid(value):
            return {"success": True, "value": value, "error": None}
    except ModelBudgetExceeded:
        raise
    except Exception:
        pass
    return {"success": False, "value": zero_value(shape, shape),
            "error": "The task result did not match the requested schema"}
