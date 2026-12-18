"""Process-owned write permissions and a private, crash-conservative operation journal."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from .client import OperationConflictError, OperationDeniedError, OperationUncertainError

SUPPORTED_MUTATIONS = frozenset({"send_message", "refund", "save_lot", "delete_lot"})


@dataclass(frozen=True)
class MutationPolicy:
    allowed: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self):
        if self.allowed - SUPPORTED_MUTATIONS:
            raise ValueError("unsupported mutation in allowlist (raise_lots is not verified)")

    @classmethod
    def from_environment(cls, env: Mapping[str, str]) -> MutationPolicy:
        mode = env.get("FUNPAY_READ_ONLY", "true").strip().lower()
        if mode not in ("true", "false"):
            raise ValueError("FUNPAY_READ_ONLY must be true or false")
        allowed = frozenset(
            x.strip() for x in env.get("FUNPAY_ALLOWED_MUTATIONS", "").split(",") if x.strip()
        )
        if mode == "true" and allowed:
            raise ValueError("read-only mode conflicts with a mutation allowlist")
        return cls(allowed)

    def check(
        self,
        operation: str,
        request_id: str | None,
        confirmation: str | None = None,
        target: int | str | None = None,
    ) -> None:
        if operation not in self.allowed:
            raise OperationDeniedError("Operation is not enabled by the process owner")
        if not isinstance(request_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_.:-]{1,128}", request_id
        ):
            raise OperationDeniedError(
                "A stable request_id of 1-128 safe ASCII characters is required"
            )
        if operation in ("refund", "delete_lot") and confirmation != f"{operation}:{target}":
            raise OperationDeniedError(
                "Exact target confirmation is required for this destructive operation"
            )


def default_journal_path() -> Path:
    configured = os.environ.get("FUNPAY_STATE_DIR", "").strip()
    if configured:
        return Path(configured).expanduser() / "operations.sqlite3"
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "funpay-mcp" / "operations.sqlite3"


class MutationJournal:
    """No files are created until the first approved mutation is reserved.

    A reservation survives process death. Unknown effects are deliberately not retryable.
    The journal contains sensitive verified receipts, never credentials or raw HTTP bodies.
    """

    def __init__(self, path: Path | None = None):
        self.path = path if path is not None else default_journal_path()

    def _connect(self, *, create: bool = True) -> sqlite3.Connection | None:
        root = self.path.parent
        if self.path.is_symlink() or root.is_symlink():
            raise ValueError("journal paths must not be symlinks")
        if not create and not self.path.exists():
            return None
        missing = []
        parent = root
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        for directory in reversed(missing):
            try:
                directory.mkdir(mode=0o700)
            except FileExistsError:
                pass
        if not root.is_dir() or root.stat().st_mode & 0o022:
            raise ValueError("journal directory must be a non-shared directory")
        flags = os.O_RDWR | os.O_NOFOLLOW
        if create:
            flags |= os.O_CREAT
        fd = os.open(self.path, flags, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("journal must be a regular file")
            if create:
                os.fchmod(fd, 0o600)
            elif stat.S_IMODE(os.fstat(fd).st_mode) != 0o600:
                raise ValueError("journal permissions must be 0600")
        finally:
            os.close(fd)
        conn = sqlite3.connect(self.path, timeout=10)
        if create:
            with conn:
                conn.execute("""CREATE TABLE IF NOT EXISTS operations (
                    account_id INTEGER NOT NULL, request_id TEXT NOT NULL,
                    operation TEXT NOT NULL, payload_hash TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('reserved','uncertain','confirmed')),
                    receipt TEXT, PRIMARY KEY(request_id))""")
        return conn

    def run(
        self,
        account_id: int,
        request_id: str,
        operation: str,
        payload: dict,
        perform: Callable[[], dict],
    ) -> tuple[dict, bool]:
        # Fixed canonical identity schema; adding journal columns does not change dedupe keys.
        identity = json.dumps(
            {"schema": 1, "operation": operation, "payload": payload},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        digest = hashlib.sha256(identity.encode()).hexdigest()
        connection = self._connect()
        if connection is None:
            raise RuntimeError("journal could not be opened")
        with closing(connection) as conn:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT account_id,operation,payload_hash,status,receipt FROM operations "
                    "WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                if row:
                    if row[:3] != (account_id, operation, digest):
                        raise OperationConflictError(
                            "request_id is already bound to another operation or payload"
                        )
                    if row[3] == "confirmed":
                        return json.loads(row[4]), True
                    raise OperationUncertainError(
                        "Operation is reserved or uncertain; reconcile before any retry"
                    )
                conn.execute(
                    "INSERT INTO operations VALUES (?,?,?,?, 'reserved',NULL)",
                    (account_id, request_id, operation, digest),
                )
            try:
                receipt = perform()
                encoded = json.dumps(receipt, ensure_ascii=False, allow_nan=False)
                with conn:
                    conn.execute(
                        "UPDATE operations SET status='confirmed',receipt=? "
                        "WHERE account_id=? AND request_id=?",
                        (encoded, account_id, request_id),
                    )
            except Exception:
                with conn:
                    conn.execute(
                        "UPDATE operations SET status='uncertain' "
                        "WHERE account_id=? AND request_id=?",
                        (account_id, request_id),
                    )
                raise OperationUncertainError(
                    "Write outcome is uncertain; inspect the exact remote target; do not retry"
                ) from None
            return receipt, False

    def status(self, account_id: int, request_id: str) -> dict:
        conn = self._connect(create=False)
        if conn is None:
            return {"status": "not_recorded"}
        with closing(conn):
            row = conn.execute(
                "SELECT operation,status FROM operations WHERE account_id=? AND request_id=?",
                (account_id, request_id),
            ).fetchone()
        return {"operation": row[0], "status": row[1]} if row else {"status": "not_recorded"}
