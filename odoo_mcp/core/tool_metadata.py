"""Shared MCP tool annotations and Odoo domain JSON Schema.

Standalone helpers for tool catalogs. No product-specific imports.
"""

from __future__ import annotations

import copy
from typing import Any, Dict

READ_ONLY_ANNOTATIONS: Dict[str, bool] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

CREATE_ANNOTATIONS: Dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}

WRITE_ANNOTATIONS: Dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}

UNLINK_ANNOTATIONS: Dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": True,
    "idempotentHint": False,
    "openWorldHint": False,
}

CALL_METHOD_ANNOTATIONS: Dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": True,
    "idempotentHint": False,
    "openWorldHint": True,
}

_READ_ONLY_TOOLS = frozenset(
    {
        "odoo.search_read",
        "odoo_search_read",
        "odoo.read",
        "odoo_read",
        "odoo.search_count",
        "odoo_search_count",
        "odoo.fields_get",
        "odoo_fields_get",
        "odoo.schema.version",
        "odoo.schema.models",
        "odoo.schema.fields",
        "odoo.domain.validate",
        "odoo.name_search",
        "odoo.picklists",
        "odoo.actions.next_steps",
        "data_export",
        "report_generator",
    }
)
_CREATE_TOOLS = frozenset({"odoo.create", "odoo_create", "data_import"})
_WRITE_TOOLS = frozenset({"odoo.write", "odoo_write"})
_UNLINK_TOOLS = frozenset({"odoo.unlink", "odoo_unlink"})
_CALL_METHOD_TOOLS = frozenset(
    {
        "odoo.execute_kw",
        "odoo_execute_kw",
        "odoo.actions.call",
        "odoo.call_method",
        "call_method",
    }
)

# Prefix/leaf Odoo domain. Every array node carries a single-object ``items``.
_DOMAIN_SCALAR_OR_LIST: Dict[str, Any] = {
    "anyOf": [
        {"type": "string"},
        {"type": "number"},
        {"type": "boolean"},
        {"type": "null"},
        {
            "type": "array",
            "items": {
                "anyOf": [
                    {"type": "string"},
                    {"type": "number"},
                    {"type": "boolean"},
                    {"type": "null"},
                ]
            },
        },
    ]
}

_ODOO_DOMAIN_JSON_SCHEMA: Dict[str, Any] = {
    "type": "array",
    "description": (
        "Odoo search domain: prefix operators '&', '|', '!' and "
        "[field, operator, value] leaf conditions"
    ),
    "items": {
        "anyOf": [
            {"type": "string", "enum": ["&", "|", "!"]},
            {
                "type": "array",
                "minItems": 3,
                "maxItems": 3,
                "items": _DOMAIN_SCALAR_OR_LIST,
            },
        ]
    },
}


def _normalize_tool_name(name: str) -> str:
    return str(name or "").strip().lower().replace("-", "_")


def annotations_for_tool(name: str) -> Dict[str, bool]:
    """Return conservative MCP tool annotations for a public tool name."""
    key = _normalize_tool_name(name)
    dotted = key.replace("_", ".")
    candidates = {key, dotted}

    if candidates & _READ_ONLY_TOOLS or key in _READ_ONLY_TOOLS:
        return dict(READ_ONLY_ANNOTATIONS)
    if candidates & _CREATE_TOOLS or key in _CREATE_TOOLS:
        return dict(CREATE_ANNOTATIONS)
    if candidates & _WRITE_TOOLS or key in _WRITE_TOOLS:
        return dict(WRITE_ANNOTATIONS)
    if candidates & _UNLINK_TOOLS or key in _UNLINK_TOOLS:
        return dict(UNLINK_ANNOTATIONS)
    if candidates & _CALL_METHOD_TOOLS or key in _CALL_METHOD_TOOLS:
        return dict(CALL_METHOD_ANNOTATIONS)
    # Unknown tools: assume arbitrary side effects and an open world.
    return dict(CALL_METHOD_ANNOTATIONS)


def odoo_domain_schema(*, description: str | None = None, **extra: Any) -> Dict[str, Any]:
    """Return a typed JSON Schema for an Odoo ``domain`` parameter."""
    schema = copy.deepcopy(_ODOO_DOMAIN_JSON_SCHEMA)
    if description:
        schema["description"] = description
    if extra:
        schema.update(extra)
    return schema
