"""Regression coverage for write authorization, ambiguity, concurrency and private state."""

import os
import stat
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import pytest

from funpay_mcp.account import FunPayAccount
from funpay_mcp.client import (
    FunPayClient,
    OperationConflictError,
    OperationDeniedError,
    OperationUncertainError,
)
from funpay_mcp.models import LotFields, Message, Order
from funpay_mcp.safety import MutationJournal, MutationPolicy, default_journal_path


def account(tmp_path, allowed):
    client = FunPayClient("OFFLINE_FIXTURE_NOT_A_REAL_KEY")
    client.id, client.username, client.csrf_token = 123, "FIXTURE_SELLER", "FIXTURE_CSRF"
    client.runner = Mock(return_value=[])
    return FunPayAccount(
        client,
        policy=MutationPolicy(frozenset(allowed)),
        journal=MutationJournal(tmp_path / "state" / "operations.sqlite3"),
    )


def order(status, *, seller_id=123, order_id="FIXTURE1"):
    return Order(
        id=order_id,
        description="OFFLINE FIXTURE",
        price=10,
        buyer_username="FIXTURE",
        buyer_id=456,
        seller_id=seller_id,
        chat_id=42,
        status=status,
    )


def test_journal_replays_verified_receipt_after_reopen(tmp_path):
    path = tmp_path / "state" / "ops.sqlite3"
    effect = Mock(return_value={"verified": True, "remote_id": 7})
    one = MutationJournal(path).run(1, "req1", "send_message", {"target": 4}, effect)
    two = MutationJournal(path).run(1, "req1", "send_message", {"target": 4}, effect)
    assert one == ({"verified": True, "remote_id": 7}, False)
    assert two == ({"verified": True, "remote_id": 7}, True)
    effect.assert_called_once()


@pytest.mark.parametrize(
    "account_id,operation,payload",
    [
        (2, "send_message", {"target": 4}),
        (1, "refund", {"target": 4}),
        (1, "send_message", {"target": 5}),
    ],
)
def test_manual_key_cannot_be_rebound(tmp_path, account_id, operation, payload):
    journal = MutationJournal(tmp_path / "state" / "ops.sqlite3")
    journal.run(1, "req1", "send_message", {"target": 4}, lambda: {"verified": True})
    effect = Mock()
    with pytest.raises(OperationConflictError):
        journal.run(account_id, "req1", operation, payload, effect)
    effect.assert_not_called()


def test_uncertain_effect_is_not_retried_after_restart(tmp_path):
    path = tmp_path / "state" / "ops.sqlite3"
    effect = Mock(side_effect=TimeoutError("PRIVATE_FIXTURE_DO_NOT_EXPOSE"))
    for _ in range(2):
        with pytest.raises(OperationUncertainError) as exc:
            MutationJournal(path).run(1, "req1", "refund", {"order": "FIXTURE"}, effect)
        assert "PRIVATE_FIXTURE" not in str(exc.value)
    effect.assert_called_once()
    assert MutationJournal(path).status(1, "req1")["status"] == "uncertain"


def test_crash_reservation_survives_reopen(tmp_path):
    class SimulatedProcessDeath(BaseException):
        pass

    path = tmp_path / "state" / "ops.sqlite3"

    def interrupted():
        raise SimulatedProcessDeath()

    with pytest.raises(SimulatedProcessDeath):
        MutationJournal(path).run(1, "req1", "refund", {}, interrupted)
    effect = Mock()
    with pytest.raises(OperationUncertainError):
        MutationJournal(path).run(1, "req1", "refund", {}, effect)
    effect.assert_not_called()
    assert MutationJournal(path).status(1, "req1")["status"] == "reserved"


def test_concurrent_same_id_invokes_effect_exactly_once(tmp_path):
    path = tmp_path / "state" / "ops.sqlite3"
    entered, release = threading.Event(), threading.Event()
    calls = []

    def perform():
        calls.append(1)
        entered.set()
        assert release.wait(5)
        return {"verified": True}

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(MutationJournal(path).run, 1, "req1", "refund", {}, perform)
        assert entered.wait(5)
        second = pool.submit(MutationJournal(path).run, 1, "req1", "refund", {}, perform)
        try:
            with pytest.raises(OperationUncertainError):
                second.result(timeout=5)
        finally:
            release.set()
        assert first.result(timeout=5) == ({"verified": True}, False)
    assert len(calls) == 1


def test_private_state_does_not_chmod_existing_parents(tmp_path):
    parent = tmp_path / "shared-parent"
    parent.mkdir(mode=0o755)
    path = parent / "managed" / "ops.sqlite3"
    previous = os.umask(0)
    try:
        MutationJournal(path).run(1, "req1", "refund", {}, lambda: {"verified": True})
    finally:
        os.umask(previous)
    assert stat.S_IMODE(parent.stat().st_mode) == 0o755
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_status_of_absent_journal_has_no_filesystem_effects(tmp_path):
    path = tmp_path / "not-created" / "ops.sqlite3"
    assert MutationJournal(path).status(1, "req1") == {"status": "not_recorded"}
    assert not path.parent.exists()


def test_directory_instead_of_db_is_not_chmodded(tmp_path):
    path = tmp_path / "database-directory"
    path.mkdir(mode=0o755)
    with pytest.raises((ValueError, OSError)):
        MutationJournal(path).run(1, "req1", "refund", {}, lambda: {})
    assert stat.S_IMODE(path.stat().st_mode) == 0o755


def test_journal_refuses_symlinks_without_changing_target(tmp_path):
    target = tmp_path / "unrelated"
    target.write_text("UNRELATED FIXTURE")
    target.chmod(0o644)
    path = tmp_path / "ops.sqlite3"
    path.symlink_to(target)
    with pytest.raises(ValueError):
        MutationJournal(path).run(1, "req1", "refund", {}, lambda: {})
    assert target.read_text() == "UNRELATED FIXTURE"
    assert stat.S_IMODE(target.stat().st_mode) == 0o644


def test_blank_state_override_is_unset(monkeypatch):
    monkeypatch.setenv("FUNPAY_STATE_DIR", " ")
    monkeypatch.setenv("XDG_STATE_HOME", "/nonsecret-fixture-state")
    assert default_journal_path() == Path("/nonsecret-fixture-state/funpay-mcp/operations.sqlite3")


@pytest.mark.parametrize(
    "env",
    [
        {"FUNPAY_READ_ONLY": "yes"},
        {"FUNPAY_ALLOWED_MUTATIONS": "refund"},
        {"FUNPAY_READ_ONLY": "false", "FUNPAY_ALLOWED_MUTATIONS": "typo"},
        {"FUNPAY_READ_ONLY": "false", "FUNPAY_ALLOWED_MUTATIONS": "raise_lots"},
    ],
)
def test_invalid_or_conflicting_configuration_fails_closed(env):
    with pytest.raises(ValueError):
        MutationPolicy.from_environment(env)


def test_no_allowlist_still_means_no_writes():
    assert not MutationPolicy.from_environment({"FUNPAY_READ_ONLY": "false"}).allowed


@pytest.mark.parametrize("confirmation", [None, "refund:OTHER", "true"])
def test_destructive_confirmation_denied_before_network(tmp_path, confirmation):
    acc = account(tmp_path, {"refund"})
    acc.client.ensure_initialized = Mock(side_effect=AssertionError("must not initialize"))
    with pytest.raises(OperationDeniedError):
        acc.refund("FIXTURE1", request_id="req1", confirmation=confirmation)
    assert not acc.journal.path.exists()
    acc.client.runner.assert_not_called()


def test_message_requires_ack_and_is_not_blindly_retried(tmp_path):
    acc = account(tmp_path, {"send_message"})
    for _ in range(2):
        with pytest.raises(OperationUncertainError):
            acc.send_message(42, "OFFLINE FIXTURE", request_id="req1")
    acc.client.runner.assert_called_once()


def test_message_uses_correct_recipient_field_and_verifies_history(tmp_path):
    acc = account(tmp_path, {"send_message"})
    acc.client.runner.return_value = [{"type": "chat_message", "data": {"id": 77}}]
    acc.get_chat_history = Mock(
        return_value=[Message(id=77, text="OFFLINE FIXTURE", chat_id=42, author_id=123)]
    )
    first = acc.send_message(42, "OFFLINE FIXTURE", 456, request_id="req1")
    second = acc.send_message(42, "OFFLINE FIXTURE", 456, request_id="req1")
    assert first.message.id == 77 and not first.replayed and second.replayed
    body = acc.client.runner.call_args.kwargs["request"]
    assert body["interlocutor_id"] == 456 and " interlocutor_id" not in body
    acc.client.runner.assert_called_once()


@pytest.mark.parametrize(
    "message",
    [
        Message(id=77, text="DIFFERENT", chat_id=42, author_id=123),
        Message(id=77, text="OFFLINE FIXTURE", chat_id=99, author_id=123),
        Message(id=77, text="OFFLINE FIXTURE", chat_id=42, author_id=456, is_incoming=True),
    ],
)
def test_foreign_or_different_message_is_not_a_success(tmp_path, message):
    acc = account(tmp_path, {"send_message"})
    acc.client.runner.return_value = [{"type": "chat_message", "data": {"id": 77}}]
    acc.get_chat_history = Mock(return_value=[message])
    with pytest.raises(OperationUncertainError):
        acc.send_message(42, "OFFLINE FIXTURE", request_id="req1")


def test_empty_refund_reply_does_not_confirm_refund(tmp_path):
    acc = account(tmp_path, {"refund"})
    acc.get_order = Mock(return_value=order("paid"))
    with pytest.raises(OperationUncertainError):
        acc.refund("FIXTURE1", request_id="req1", confirmation="refund:FIXTURE1")
    assert acc.journal.status(123, "req1")["status"] == "uncertain"


def test_refund_requires_exact_readback_and_replays_receipt(tmp_path):
    acc = account(tmp_path, {"refund"})
    acc.get_order = Mock(side_effect=[order("paid"), order("refunded")])
    one = acc.refund("FIXTURE1", request_id="req1", confirmation="refund:FIXTURE1")
    two = acc.refund("FIXTURE1", request_id="req1", confirmation="refund:FIXTURE1")
    assert one.success and two.success and two.replayed
    acc.client.runner.assert_called_once()
    assert acc.get_order.call_count == 2


def test_cannot_refund_another_sellers_order(tmp_path):
    acc = account(tmp_path, {"refund"})
    acc.get_order = Mock(return_value=order("paid", seller_id=999))
    with pytest.raises(OperationUncertainError):
        acc.refund("FIXTURE1", request_id="req1", confirmation="refund:FIXTURE1")
    acc.client.runner.assert_not_called()


def test_lot_save_needs_matching_fields_not_empty_ack(tmp_path):
    acc = account(tmp_path, {"save_lot"})
    acc.get_lot_fields = Mock(return_value=LotFields(lot_id=12, fields={"price": "10"}))
    with pytest.raises(OperationUncertainError):
        acc.save_lot(12, {"price": "20"}, request_id="req1")


def test_lot_save_verifies_exact_target(tmp_path):
    acc = account(tmp_path, {"save_lot"})
    acc.get_lot_fields = Mock(
        side_effect=[
            LotFields(lot_id=12, fields={"price": "10"}),
            LotFields(lot_id=12, fields={"price": "20"}),
        ]
    )
    assert acc.save_lot(12, {"price": "20"}, request_id="req1").success


@pytest.mark.parametrize("fields", [{"deleted": "1"}, {"offer_id": 999}, {"csrf_token": "FIXTURE"}])
def test_save_permission_cannot_bypass_delete_or_target_scope(tmp_path, fields):
    acc = account(tmp_path, {"save_lot"})
    with pytest.raises(ValueError):
        acc.save_lot(12, fields, request_id="req1")
    acc.client.runner.assert_not_called()
    assert not acc.journal.path.exists()


def test_delete_does_not_report_success_when_readback_disappears(tmp_path):
    acc = account(tmp_path, {"delete_lot"})
    acc.get_lot_fields = Mock(
        side_effect=[LotFields(lot_id=12, fields={"deleted": "0"}), ValueError()]
    )
    with pytest.raises(OperationUncertainError):
        acc.delete_lot(12, request_id="req1", confirmation="delete_lot:12")
    acc.client.runner.assert_called_once()


def test_unresolvable_chat_alias_is_denied_before_any_network_or_reservation(tmp_path):
    acc = account(tmp_path, {"send_message"})
    acc.client.ensure_initialized = Mock(side_effect=AssertionError("must not initialize"))
    with pytest.raises(ValueError, match="canonical"):
        acc.send_message("users-123-456", "OFFLINE FIXTURE", request_id="alias1")
    acc.client.runner.assert_not_called()
    assert not acc.journal.path.exists()


@pytest.mark.parametrize("initial,requested,final", [(False, "1", True), (True, "0", False)])
def test_lot_checkbox_can_be_toggled_with_real_form_parser(tmp_path, initial, requested, final):
    from funpay_mcp.parsers import parse_lot_fields

    def editor(checked):
        source = (
            '<form action="/lots/offer/save"><input name="offer_id" value="12">'
            '<input type="checkbox" name="active" value="1"'
            + (" checked" if checked else "")
            + "></form>"
        )
        return LotFields(lot_id=12, fields=parse_lot_fields(source, lot_id=12))

    acc = account(tmp_path, {"save_lot"})
    acc.get_lot_fields = Mock(side_effect=[editor(initial), editor(final)])
    receipt = acc.save_lot(12, {"active": requested}, request_id="toggle1")
    assert receipt.success
    acc.client.runner.assert_called_once()
