"""mcpbay.json: the variables a hosted server needs and, optionally, its tools.

Reference: https://mcpbay.pro/docs/mcpbay-json.html
JSON Schema:  https://mcpbay.pro/schemas/mcpbay.schema.json

The file sits next to the Dockerfile; if it is not there, in the repository
root. Unknown keys are ignored, so "$schema" is fine.
"""
from __future__ import annotations

import json
import posixpath
import re

FILE_NAME = "mcpbay.json"

NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
RESERVED_NAMES = frozenset({"PORT"})
RESERVED_PREFIXES = ("MCPBAY_",)
MAX_ENV = 32
SCOPES = ("server", "user")
MAX_ENV_DESCRIPTION = 300
MAX_ENV_PLACEHOLDER = 100
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
MAX_TOOLS = 200
MAX_TITLE = 200
MAX_DESCRIPTION = 2000


class ManifestError(ValueError):
    pass


def paths_for(dockerfile_path: str | None) -> list[str]:
    """Where mcpbay.json is looked for, in order: next to the Dockerfile, then the root."""
    folder = posixpath.dirname((dockerfile_path or "").strip().strip("/"))
    near = [f"{folder}/{FILE_NAME}"] if folder else []
    return [*near, FILE_NAME]


def _load(text: str) -> dict:
    try:
        doc = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ManifestError(f"not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise ManifestError("the top level must be a JSON object")
    return doc


def _text(item: dict, key: str, limit: int, where: str) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ManifestError(f"{where}.{key} must be a string")
    value = value.strip()
    if len(value) > limit:
        raise ManifestError(f"{where}.{key} is longer than {limit} characters")
    if CONTROL_RE.search(value):
        raise ManifestError(f"{where}.{key} has control characters")
    return value or None


def parse_env(text: str) -> list[dict] | None:
    """The "env" section. None: no section; []: declared empty."""
    doc = _load(text)
    if "env" not in doc:
        return None
    env = doc["env"]
    if not isinstance(env, list):
        raise ManifestError('"env" must be a list')
    out: list[dict] = []
    seen: set[str] = set()
    for i, item in enumerate(env):
        where = f"env[{i}]"
        if not isinstance(item, dict):
            raise ManifestError(f"{where} must be an object")
        name = item.get("name")
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            raise ManifestError(f"{where}.name must match {NAME_RE.pattern}")
        if name in RESERVED_NAMES or name.startswith(RESERVED_PREFIXES):
            raise ManifestError(f"{where}.name {name!r} is reserved by the platform")
        scope = item.get("scope", "server")
        if scope not in SCOPES:
            raise ManifestError(f'{where}.scope must be "server" or "user"')
        description = _text(item, "description", MAX_ENV_DESCRIPTION, where)
        placeholder = _text(item, "placeholder", MAX_ENV_PLACEHOLDER, where)
        required = item.get("isRequired", item.get("required"))
        if "isRequired" in item and "required" in item and item["required"] != required:
            raise ManifestError(f"{where}: isRequired and required disagree")
        is_secret = item.get("isSecret", True)
        if not isinstance(is_secret, bool):
            raise ManifestError(f"{where}.isSecret must be true or false")
        if name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "scope": scope, "isRequired": required is True,
                    "isSecret": is_secret, "description": description,
                    "placeholder": placeholder})
    if len(out) > MAX_ENV:
        raise ManifestError(f"more than {MAX_ENV} variables")
    return out


def parse_tools(text: str) -> list[dict] | None:
    """The "tools" section. None: no section."""
    doc = _load(text)
    if "tools" not in doc:
        return None
    tools = doc["tools"]
    if not isinstance(tools, list):
        raise ManifestError('"tools" must be a list')
    if len(tools) > MAX_TOOLS:
        raise ManifestError(f"more than {MAX_TOOLS} tools")
    out: list[dict] = []
    seen: set[str] = set()
    for i, item in enumerate(tools):
        where = f"tools[{i}]"
        if not isinstance(item, dict):
            raise ManifestError(f"{where} must be an object")
        name = item.get("name")
        if not isinstance(name, str) or not TOOL_NAME_RE.fullmatch(name):
            raise ManifestError(f"{where}.name must match {TOOL_NAME_RE.pattern}")
        if name in seen:
            raise ManifestError(f"{where}.name {name!r} is duplicated")
        seen.add(name)
        desc = item.get("description")
        if not isinstance(desc, str) or not desc.strip():
            raise ManifestError(f"{where}.description is required")
        if len(desc) > MAX_DESCRIPTION:
            raise ManifestError(f"{where}.description is longer than {MAX_DESCRIPTION} characters")
        title = item.get("title")
        if title is not None and (not isinstance(title, str) or len(title) > MAX_TITLE):
            raise ManifestError(f"{where}.title must be a string up to {MAX_TITLE} characters")
        schema = item.get("inputSchema", item.get("input_schema"))
        if schema is not None and not isinstance(schema, dict):
            raise ManifestError(f"{where}.inputSchema must be an object")
        out.append({"name": name, "title": title or None, "description": desc.strip(),
                    "inputSchema": schema})
    return out


def validate(text: str) -> tuple[list[dict], list[dict] | None]:
    """Both sections at once; raises ManifestError on the first problem."""
    return parse_env(text) or [], parse_tools(text)
