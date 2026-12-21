"""XML-RPC / Odoo fault message sanitization."""

from __future__ import annotations

import logging
from unittest.mock import patch
from xmlrpc.client import Fault

import pytest

from odoo_mcp.core.fault_sanitizer import sanitize_odoo_fault_message
from odoo_mcp.core.xmlrpc_handler import XMLRPCHandler
from odoo_mcp.error_handling.exceptions import (
    AuthError,
    OdooMCPError,
    OdooMethodNotFoundError,
    ProtocolError,
)
from odoo_mcp.performance.caching import initialize_cache_manager, reset_cache_manager


def test_preserves_clean_business_fault():
    assert sanitize_odoo_fault_message("Operation not allowed") == "Operation not allowed"
    wrapped = sanitize_odoo_fault_message("<Fault 2: 'Operation not allowed'>")
    assert wrapped == "Operation not allowed"
    assert "Fault" not in wrapped


def test_strips_traceback_and_keeps_business_text():
    fault = Fault(
        1,
        "Traceback (most recent call last):\n"
        '  File "/opt/odoo/odoo/http.py", line 12, in dispatch\n'
        "    result = endpoint(**kwargs)\n"
        '  File "/usr/lib/python3/dist-packages/odoo/models.py", line 99, in write\n'
        "    raise UserError(_('Operation not allowed'))\n"
        "odoo.exceptions.UserError: Operation not allowed\n",
    )
    clean = sanitize_odoo_fault_message(str(fault))
    assert "Operation not allowed" in clean
    assert "Traceback (most recent call last):" not in clean
    assert "/opt/" not in clean
    assert "/usr/" not in clean
    assert 'File "' not in clean


def test_redacts_paths_user_details_and_url_userinfo():
    raw = (
        "AccessError: denied\n"
        '  File "/app/odoo/addons/base/models.py", line 4, in check\n'
        "path /var/lib/odoo/sessions and /home/odoo/.local/share\n"
        "User: Mitchell Admin\n"
        "callback https://alice:s3cret@odoo.example/xmlrpc/2/object\n"
        "password=hunter2 api_key=abcd1234 token=tok_live"
    )
    clean = sanitize_odoo_fault_message(raw)
    assert "/app/" not in clean
    assert "/var/" not in clean
    assert "/home/" not in clean
    assert 'File "' not in clean
    assert "/app/" not in clean
    assert "Mitchell Admin" not in clean
    assert "alice:s3cret@" not in clean
    assert "hunter2" not in clean
    assert "abcd1234" not in clean
    assert "tok_live" not in clean
    assert "denied" in clean or "AccessError" in clean


def test_redacts_file_single_quotes():
    clean = sanitize_odoo_fault_message("File '/opt/odoo/service.py' exploded")
    assert "/opt/" not in clean
    assert "File '" not in clean or "[redacted]" in clean


def test_redacts_username_only_url_userinfo():
    clean = sanitize_odoo_fault_message(
        "cannot reach https://alice@odoo.example/xmlrpc from worker"
    )
    assert "alice@" not in clean
    assert "https://alice@odoo.example/xmlrpc" not in clean
    assert "odoo.example/xmlrpc" in clean


def test_redacts_quoted_credentials_with_spaces():
    raw = 'login failed password="my secret pass" api_key=\'tok 123\' token="a b c"'
    clean = sanitize_odoo_fault_message(raw)
    assert "my secret pass" not in clean
    assert "tok 123" not in clean
    assert "a b c" not in clean
    assert "password=" in clean
    assert "api_key=" in clean
    assert "token=" in clean


def test_redacts_authorization_bearer_token_fully():
    clean = sanitize_odoo_fault_message(
        "denied Authorization: Bearer supersecrettoken123 from gateway"
    )
    assert "supersecrettoken123" not in clean
    assert "Bearer supersecrettoken123" not in clean


def test_redacts_quoted_json_credential_keys():
    raw = '{"password": "my secret pass", "api_key": "tok 123", "token": "a b c"}'
    clean = sanitize_odoo_fault_message(raw)
    assert "my secret pass" not in clean
    assert "tok 123" not in clean
    assert "a b c" not in clean


def test_redacts_authorization_basic_credential_fully():
    clean = sanitize_odoo_fault_message(
        "denied Authorization: Basic dXNlcjpzZWNyZXQ= from gateway"
    )
    assert "dXNlcjpzZWNyZXQ=" not in clean
    assert "Basic dXNlcjpzZWNyZXQ=" not in clean


def test_redacts_authorization_digest_params_fully():
    clean = sanitize_odoo_fault_message(
        'Authorization: Digest username=alice, response=secretvalue, nonce="n1"'
    )
    assert "secretvalue" not in clean
    assert "response=" not in clean
    assert "nonce=" not in clean
    assert "alice" not in clean
    assert 'nonce="n1"' not in clean


def test_redacts_tmp_and_srv_filesystem_paths():
    clean = sanitize_odoo_fault_message(
        "failed reading /tmp/secret.txt and /srv/odoo/config.conf"
    )
    assert "/tmp/secret.txt" not in clean
    assert "/srv/odoo/config.conf" not in clean
    assert "/tmp/" not in clean
    assert "/srv/" not in clean


def test_redacts_client_secret_and_refresh_token_json_keys():
    raw = '{"client_secret": "s3cr3t", "refresh_token": "r3fr3sh"}'
    clean = sanitize_odoo_fault_message(raw)
    assert "s3cr3t" not in clean
    assert "r3fr3sh" not in clean


def test_redacts_quoted_password_containing_bearer_word():
    clean = sanitize_odoo_fault_message('password="alpha beta Bearer gamma"')
    assert "alpha" not in clean
    assert "beta" not in clean
    assert "gamma" not in clean
    assert "Bearer gamma" not in clean


@pytest.fixture
def handler_config():
    reset_cache_manager()
    initialize_cache_manager({"cache_ttl": 300, "cache_type": "memory", "cache_max_size": 100})
    yield {
        "odoo_url": "http://mock-odoo:8069",
        "database": "mock_db",
        "username": "global_user",
        "api_key": "global_key",
        "tls_version": "TLSv1.3",
    }
    reset_cache_manager()


class _FaultProxy:
    def __init__(self, url, context=None, allow_none=True):
        self.url = url

    def execute_kw(self, *args, **kwargs):
        raise Fault(
            2,
            "Traceback (most recent call last):\n"
            '  File "/opt/odoo/odoo/models.py", line 10, in write\n'
            "odoo.exceptions.UserError: Operation not allowed\n"
            "User: Secret Person\n"
            "https://admin:password@odoo.internal/xmlrpc",
        )

    def authenticate(self, *args, **kwargs):
        return 1

    def close(self):
        return None


@pytest.mark.asyncio
async def test_execute_kw_raises_sanitized_validation_error(handler_config, caplog):
    with patch("odoo_mcp.core.xmlrpc_handler.ServerProxy", _FaultProxy):
        handler = XMLRPCHandler(handler_config)
        handler.global_uid = 1
        handler.global_password = "global_key"
        with caplog.at_level(logging.ERROR):
            with pytest.raises(Exception) as caught:
                await handler.execute_kw("res.partner", "write", [[1], {"name": "x"}], {})
    message = str(caught.value)
    assert "Operation not allowed" in message
    assert "Traceback (most recent call last):" not in message
    assert "/opt/" not in message
    assert "Secret Person" not in message
    assert "admin:password@" not in message
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "Traceback (most recent call last):" not in logged
    assert "/opt/" not in logged
    assert "admin:password@" not in logged


@pytest.mark.asyncio
async def test_execute_kw_protocol_error_keeps_clean_fault(handler_config):
    class CleanProxy(_FaultProxy):
        def execute_kw(self, *args, **kwargs):
            raise Fault(2, "Operation not allowed")

    with patch("odoo_mcp.core.xmlrpc_handler.ServerProxy", CleanProxy):
        handler = XMLRPCHandler(handler_config)
        handler.global_uid = 1
        handler.global_password = "global_key"
        with pytest.raises(ProtocolError, match="Operation not allowed") as caught:
            await handler.execute_kw("res.partner", "write", [[1], {"name": "x"}], {})
    err = caught.value
    assert err.__cause__ is None
    assert err.__suppress_context__ is True
    assert err.original_exception is None


@pytest.mark.asyncio
async def test_authenticate_fault_suppresses_raw_fault_context(handler_config):
    class AuthFaultProxy(_FaultProxy):
        def authenticate(self, *args, **kwargs):
            raise Fault(1, "Access Denied password=secret")

    with patch("odoo_mcp.core.xmlrpc_handler.ServerProxy", AuthFaultProxy):
        handler = XMLRPCHandler(handler_config)
        handler.common = AuthFaultProxy("http://mock-odoo:8069")
        with pytest.raises(AuthError, match="Authentication failed") as caught:
            await handler._perform_authentication("mock_user", "mock_pass", "mock_db")
    err = caught.value
    assert "secret" not in str(err)
    assert err.__cause__ is None
    assert err.__suppress_context__ is True
    assert err.original_exception is None


@pytest.mark.asyncio
async def test_xmlrpc_call_fault_suppresses_raw_fault_context(handler_config):
    class CallFaultProxy(_FaultProxy):
        def version(self, *args, **kwargs):
            raise Fault(2, "Operation not allowed")

    with patch("odoo_mcp.core.xmlrpc_handler.ServerProxy", CallFaultProxy):
        handler = XMLRPCHandler(handler_config)
        handler.common = CallFaultProxy("http://mock-odoo:8069")
        with pytest.raises(OdooMCPError, match="Call failed") as caught:
            await handler.call("common", "version", [])
    err = caught.value
    assert err.__cause__ is None
    assert err.__suppress_context__ is True
    assert err.original_exception is None


@pytest.mark.asyncio
async def test_method_not_found_sanitizes_method_and_model(handler_config):
    class MethodMissingProxy(_FaultProxy):
        def execute_kw(self, *args, **kwargs):
            raise Fault(
                1,
                "The method '/opt/odoo/password=hunter2' does not exist on "
                "the model '/home/odoo/api_key=abcd1234'",
            )

    with patch("odoo_mcp.core.xmlrpc_handler.ServerProxy", MethodMissingProxy):
        handler = XMLRPCHandler(handler_config)
        handler.global_uid = 1
        handler.global_password = "global_key"
        with pytest.raises(OdooMethodNotFoundError) as caught:
            await handler.execute_kw("res.partner", "write", [[1], {"name": "x"}], {})
    err = caught.value
    message = str(err)
    assert "/opt/" not in message
    assert "/home/" not in message
    assert "hunter2" not in message
    assert "abcd1234" not in message
    assert "/opt/" not in err.method
    assert "/home/" not in err.model
    assert "hunter2" not in err.method
    assert "abcd1234" not in err.model
    assert err.__cause__ is None
    assert err.__suppress_context__ is True
    assert err.original_exception is None
