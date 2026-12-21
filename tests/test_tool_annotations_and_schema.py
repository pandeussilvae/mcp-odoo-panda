"""Tool annotations and typed Odoo domain JSON Schema coverage."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import pytest

import jsonschema

from odoo_mcp.core.capabilities_manager import CapabilitiesManager
from odoo_mcp.core.mcp_sdk_server import _tool_catalog
from odoo_mcp.core.mcp_server import OdooMCPServer
from odoo_mcp.core.tool_metadata import (
    CALL_METHOD_ANNOTATIONS,
    CREATE_ANNOTATIONS,
    READ_ONLY_ANNOTATIONS,
    UNLINK_ANNOTATIONS,
    WRITE_ANNOTATIONS,
    annotations_for_tool,
    odoo_domain_schema,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE = REPO_ROOT / "odoo_mcp" / "core"

TEST_CONFIG = {
    "protocol": "xmlrpc",
    "connection_type": "stdio",
    "odoo_url": "http://test.odoo.com",
    "database": "test_db",
    "uid": "test_user",
    "password": "test_pass",
    "username": "test_user",
    "api_key": "test_pass",
    "requests_per_minute": 120,
    "rate_limit_max_wait_seconds": 5,
    "pool_size": 5,
    "timeout": 30,
    "session_timeout_minutes": 60,
    "allowed_origins": ["*"],
    "logging": {
        "level": "INFO",
        "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    },
}

EXPECTED_BY_NAME = {
    "odoo.search_read": READ_ONLY_ANNOTATIONS,
    "odoo_search_read": READ_ONLY_ANNOTATIONS,
    "odoo.read": READ_ONLY_ANNOTATIONS,
    "odoo_read": READ_ONLY_ANNOTATIONS,
    "odoo.search_count": READ_ONLY_ANNOTATIONS,
    "odoo.fields_get": READ_ONLY_ANNOTATIONS,
    "odoo.schema.models": READ_ONLY_ANNOTATIONS,
    "odoo.schema.fields": READ_ONLY_ANNOTATIONS,
    "odoo.create": CREATE_ANNOTATIONS,
    "odoo_create": CREATE_ANNOTATIONS,
    "odoo.write": WRITE_ANNOTATIONS,
    "odoo_write": WRITE_ANNOTATIONS,
    "odoo.unlink": UNLINK_ANNOTATIONS,
    "odoo_unlink": UNLINK_ANNOTATIONS,
    "odoo.execute_kw": CALL_METHOD_ANNOTATIONS,
    "odoo_execute_kw": CALL_METHOD_ANNOTATIONS,
    "odoo.actions.call": CALL_METHOD_ANNOTATIONS,
}


def _annotation_dict(raw: Any) -> Dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return {
            "readOnlyHint": raw.get("readOnlyHint", raw.get("read_only_hint")),
            "destructiveHint": raw.get("destructiveHint", raw.get("destructive_hint")),
            "idempotentHint": raw.get("idempotentHint", raw.get("idempotent_hint")),
            "openWorldHint": raw.get("openWorldHint", raw.get("open_world_hint")),
        }
    dumped = raw.model_dump(by_alias=True, exclude_none=True)
    return {
        "readOnlyHint": dumped.get("readOnlyHint"),
        "destructiveHint": dumped.get("destructiveHint"),
        "idempotentHint": dumped.get("idempotentHint"),
        "openWorldHint": dumped.get("openWorldHint"),
    }


def _assert_annotations(name: str, raw: Any) -> None:
    expected = EXPECTED_BY_NAME.get(name) or annotations_for_tool(name)
    got = _annotation_dict(raw)
    for key, value in expected.items():
        assert got.get(key) is value, f"{name} {key}: expected {value}, got {got.get(key)}"


def _walk_arrays(node: Any, path: str = "$") -> Iterable[Tuple[str, Dict[str, Any]]]:
    if isinstance(node, dict):
        if node.get("type") == "array":
            yield path, node
        for key, value in node.items():
            yield from _walk_arrays(value, f"{path}.{key}")
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            yield from _walk_arrays(value, f"{path}[{idx}]")


def _domain_nodes(schema: Any) -> List[Tuple[str, Dict[str, Any]]]:
    found: List[Tuple[str, Dict[str, Any]]] = []

    def visit(node: Any, path: str, under_domain: bool) -> None:
        if isinstance(node, dict):
            next_domain = under_domain or path.endswith(".domain")
            if next_domain and node.get("type") == "array":
                found.append((path, node))
            for key, value in node.items():
                visit(value, f"{path}.{key}", next_domain or key == "domain")
        elif isinstance(node, list):
            for idx, value in enumerate(node):
                visit(value, f"{path}[{idx}]", under_domain)

    visit(schema, "$", False)
    return found


def test_sdk_catalog_annotations_and_domain_items():
    tools = _tool_catalog()
    names = {tool.name for tool in tools}
    assert {"odoo.search_read", "odoo.create", "odoo.write", "odoo.unlink", "odoo.execute_kw"} <= names
    for tool in tools:
        _assert_annotations(tool.name, tool.annotations)
        schema = tool.input_schema
        for path, array_schema in _domain_nodes(schema):
            assert "items" in array_schema, f"SDK {tool.name} {path} missing items"
            for nested_path, nested in _walk_arrays(array_schema, path):
                assert "items" in nested, f"SDK {tool.name} {nested_path} missing items"


def test_capabilities_manager_annotations_and_domain_items():
    manager = CapabilitiesManager(TEST_CONFIG)
    names = set(manager.tools)
    assert {"odoo_search_read", "odoo_create", "odoo_write", "odoo_unlink", "odoo_execute_kw"} <= names
    listed = {item["name"]: item for item in manager.list_tools()}
    for name, tool in manager.tools.items():
        _assert_annotations(name, tool.annotations)
        _assert_annotations(name, listed[name]["annotations"])
        for source in (tool.parameters, tool.inputSchema):
            if not source:
                continue
            for path, array_schema in _domain_nodes(source):
                assert "items" in array_schema, f"capabilities {name} {path} missing items"
                for nested_path, nested in _walk_arrays(array_schema, path):
                    assert "items" in nested, f"capabilities {name} {nested_path} missing items"


@pytest.mark.asyncio
async def test_mcp_server_annotations_and_domain_items():
    server = OdooMCPServer(TEST_CONFIG)
    try:
        tools = await server.list_tools()
        names = {tool.name for tool in tools}
        assert {"odoo.search_read", "odoo.create", "odoo.write", "odoo.actions.call", "odoo_unlink"} <= names
        for tool in tools:
            _assert_annotations(tool.name, tool.annotations)
            for source in (tool.parameters, tool.inputSchema):
                if not source:
                    continue
                for path, array_schema in _domain_nodes(source):
                    assert "items" in array_schema, f"mcp_server {tool.name} {path} missing items"
                    for nested_path, nested in _walk_arrays(array_schema, path):
                        assert "items" in nested, f"mcp_server {tool.name} {nested_path} missing items"
        listed = await server._handle_list_tools(type("Req", (), {"id": 1})())
        for item in listed["result"]["tools"]:
            _assert_annotations(item["name"], item.get("annotations"))
    finally:
        await server.stop()


def _assert_strict_array_items(schema: Any, label: str, *, require_items: bool = False) -> None:
    for path, array_schema in _walk_arrays(schema):
        if "items" not in array_schema:
            assert not require_items, f"{label} {path} missing items"
            continue
        items = array_schema.get("items")
        assert isinstance(items, dict), (
            f"{label} {path} items must be a single object, got {type(items).__name__}"
        )
        assert items != {}, f"{label} {path} items must not be empty {{}}"


def test_domain_schema_prefix_and_leaf_items():
    schema = odoo_domain_schema()
    assert schema["type"] == "array"
    assert "items" in schema
    any_of = schema["items"]["anyOf"]
    assert {"type": "string", "enum": ["&", "|", "!"]} in any_of
    leaf = next(item for item in any_of if item.get("type") == "array")
    assert leaf["minItems"] == 3
    assert leaf["maxItems"] == 3
    assert "items" in leaf
    _assert_strict_array_items(schema, "domain schema", require_items=True)


def test_execute_kw_args_schema_accepts_nested_arrays():
    tool = next(item for item in _tool_catalog() if item.name == "odoo.execute_kw")
    args_schema = tool.input_schema["properties"]["args"]
    assert args_schema["type"] == "array"
    assert isinstance(args_schema.get("items"), dict)
    assert args_schema["items"] != {}
    _assert_strict_array_items(args_schema, "odoo.execute_kw args", require_items=True)
    nested_domain_args = [
        ["&", ["name", "=", "Test"], ["id", "in", [1, 2, 3]]],
        ["name"],
    ]
    jsonschema.validate(nested_domain_args, args_schema)


def test_no_array_schema_uses_list_items_or_empty_object():
    _assert_strict_array_items(odoo_domain_schema(), "domain schema", require_items=True)
    for tool in _tool_catalog():
        _assert_strict_array_items(tool.input_schema, f"SDK {tool.name}", require_items=True)
    manager = CapabilitiesManager(TEST_CONFIG)
    for name, tool in manager.tools.items():
        if tool.parameters:
            _assert_strict_array_items(tool.parameters, f"capabilities parameters {name}")
        if tool.inputSchema:
            _assert_strict_array_items(tool.inputSchema, f"capabilities inputSchema {name}")


def test_source_domain_arrays_have_items():
    """Every domain array literal left in the three catalog files has items."""
    for filename in ("capabilities_manager.py", "mcp_sdk_server.py", "mcp_server.py"):
        source = (CORE / filename).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            keys = []
            for key in node.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    keys.append(key.value)
            if "domain" not in keys:
                continue
            # Domain values are helper calls after hardening; leftover dicts
            # must still declare items on array schemas.
            for key, value in zip(node.keys, node.values):
                if not (isinstance(key, ast.Constant) and key.value == "domain"):
                    continue
                if isinstance(value, ast.Dict):
                    literal_keys = [
                        k.value for k in value.keys if isinstance(k, ast.Constant)
                    ]
                    assert "items" in literal_keys, f"{filename} domain array missing items"


def test_changed_files_have_no_odward_connect_domain_imports():
    changed = [
        CORE / "tool_metadata.py",
        CORE / "fault_sanitizer.py",
        CORE / "capabilities_manager.py",
        CORE / "mcp_sdk_server.py",
        CORE / "mcp_server.py",
        CORE / "xmlrpc_handler.py",
    ]
    forbidden_imports = (
        "apps.mcp",
        "odward_mcp",
        "from odward",
        "import odward",
    )
    for path in changed:
        text = path.read_text(encoding="utf-8")
        for needle in forbidden_imports:
            assert needle not in text, f"{path.name} contains {needle}"
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("apps"), path.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("apps"), path.name
                assert "odward" not in node.module.split("."), path.name
