"""Vault Lock: the operating system confirms the owner before history is shown.

Bastion never asks for, sees or stores a PIN or password. It asks the operating
system "is this the owner?" and gets back only yes or no:

    Windows   Windows Hello, which always offers the account PIN (Windows Security box)
    macOS     the Mac login password (LocalAuthentication)
    Linux     the account password, through the system's polkit prompt (pkexec)

The operating system decides which sign-in methods its box offers; on Windows the
PIN is always one of them. Verification fails closed: anything but a clear "verified"
from the operating system keeps the vault locked. If the computer cannot verify its
owner at all (no PIN set up, blocked by policy, no polkit), Vault Lock cannot protect
anything and Settings says so plainly, instead of locking the user out of their history.

What it protects: the history panel, and the whole window after a period without use
(the window is covered until the owner unlocks it). The unlocked state is kept in
Python and checked by every protected method, not only by the page.
"""
from __future__ import annotations

import enum
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

REASON = "Unlock Bastion to see your redaction history"


class Result(str, enum.Enum):
    VERIFIED = "verified"
    CANCELLED = "cancelled"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


@dataclass(frozen=True)
class Availability:
    available: bool
    method: str        # shown to the user: "Windows PIN", "Mac password", ...
    detail: str        # why not, when not available


# ------------------------------------------------------------------------------------ Windows

def _windows_availability() -> Availability:
    try:
        import asyncio

        import winrt.windows.foundation  # noqa: F401  (makes Windows async results awaitable)
        from winrt.windows.security.credentials.ui import (
            UserConsentVerifier,
            UserConsentVerifierAvailability as A,
        )
    except ImportError:
        return Availability(False, "Windows PIN", "Windows Hello support is not installed (run `uv sync`).")

    async def check():
        return await UserConsentVerifier.check_availability_async()

    try:
        state = asyncio.run(check())
    except Exception as exc:  # noqa: BLE001
        return Availability(False, "Windows PIN", f"Windows Hello could not be reached ({type(exc).__name__}).")
    messages = {
        A.DEVICE_NOT_PRESENT: "Windows Hello is not available on this computer.",
        A.NOT_CONFIGURED_FOR_USER: "Set up a Windows Hello PIN in Settings > Accounts > Sign-in options first.",
        A.DISABLED_BY_POLICY: "Windows Hello is turned off by your organisation's policy.",
        A.DEVICE_BUSY: "Windows Hello is busy. Try again in a moment.",
    }
    if state == A.AVAILABLE:
        return Availability(True, "Windows PIN", "")
    return Availability(False, "Windows PIN", messages.get(state, f"Windows Hello is not available ({state})."))


def _windows_verify(reason: str) -> Result:
    import asyncio

    import winrt.windows.foundation  # noqa: F401
    from winrt.windows.security.credentials.ui import UserConsentVerificationResult as R, UserConsentVerifier

    async def ask():
        return await UserConsentVerifier.request_verification_async(reason)

    try:
        outcome = asyncio.run(ask())
    except Exception:  # noqa: BLE001
        return Result.FAILED
    if outcome == R.VERIFIED:
        return Result.VERIFIED
    if outcome == R.CANCELED:
        return Result.CANCELLED
    if outcome in (R.DEVICE_NOT_PRESENT, R.NOT_CONFIGURED_FOR_USER, R.DISABLED_BY_POLICY):
        return Result.UNAVAILABLE
    return Result.FAILED


# ------------------------------------------------------------------------------------ macOS

def _mac_availability() -> Availability:
    try:
        import LocalAuthentication as LA  # noqa: N814
    except ImportError:
        return Availability(False, "Mac password", "macOS authentication support is not installed (run `uv sync`).")
    ok, _ = LA.LAContext.alloc().init().canEvaluatePolicy_error_(LA.LAPolicyDeviceOwnerAuthentication, None)
    return Availability(bool(ok), "Mac password", "" if ok else "This Mac has no login password set.")


def _mac_verify(reason: str) -> Result:
    import LocalAuthentication as LA  # noqa: N814

    done = threading.Event()
    box: dict[str, object] = {}

    def reply(success: bool, error: object) -> None:
        box["ok"], box["error"] = success, error
        done.set()

    LA.LAContext.alloc().init().evaluatePolicy_localizedReason_reply_(
        LA.LAPolicyDeviceOwnerAuthentication, reason, reply)
    if not done.wait(300):
        return Result.FAILED
    if box.get("ok"):
        return Result.VERIFIED
    code = getattr(box.get("error"), "code", lambda: None)()
    return Result.CANCELLED if code in (-2, -4) else Result.FAILED  # user / system cancel


# ------------------------------------------------------------------------------------ Linux

def _linux_availability() -> Availability:
    if shutil.which("pkexec") is None:
        return Availability(False, "account password", "This system has no polkit password prompt (pkexec).")
    return Availability(True, "account password", "")


def _linux_verify(reason: str) -> Result:
    try:
        code = subprocess.run(["pkexec", "--disable-internal-agent", "/bin/true"], timeout=300).returncode
    except (OSError, subprocess.TimeoutExpired):
        return Result.FAILED
    return {0: Result.VERIFIED, 126: Result.CANCELLED, 127: Result.FAILED}.get(code, Result.FAILED)


# ------------------------------------------------------------------------------------ public

def availability() -> Availability:
    try:
        if sys.platform == "win32":
            return _windows_availability()
        if sys.platform == "darwin":
            return _mac_availability()
        return _linux_availability()
    except Exception as exc:  # noqa: BLE001  (fail closed, never crash the app)
        return Availability(False, "system sign-in", f"Could not check ({type(exc).__name__}).")


def verify_owner(reason: str = REASON) -> Result:
    if not availability().available:
        return Result.UNAVAILABLE
    try:
        if sys.platform == "win32":
            return _windows_verify(reason)
        if sys.platform == "darwin":
            return _mac_verify(reason)
        return _linux_verify(reason)
    except Exception:  # noqa: BLE001
        return Result.FAILED


class Vault:
    """Unlocked state, kept in Python. `verifier` can be replaced in tests."""

    def __init__(self, verifier=verify_owner, clock=time.monotonic) -> None:
        self._verifier = verifier
        self._clock = clock
        self._unlocked_until = 0.0
        self._lock = threading.Lock()
        self._busy = False

    def is_unlocked(self, lock_minutes: int) -> bool:
        if lock_minutes == 0:  # "never lock" still needs one unlock per session
            return self._unlocked_until > 0
        return self._clock() < self._unlocked_until

    def unlock(self, lock_minutes: int) -> Result:
        with self._lock:
            if self._busy:
                return Result.FAILED
            self._busy = True
        try:
            result = self._verifier(REASON)
        finally:
            self._busy = False
        if result is Result.VERIFIED:
            self._extend(lock_minutes)
        return result

    def touch(self, lock_minutes: int) -> None:
        """Activity in the window keeps an unlocked vault open."""
        if self.is_unlocked(lock_minutes):
            self._extend(lock_minutes)

    def lock(self) -> None:
        self._unlocked_until = 0.0

    def _extend(self, lock_minutes: int) -> None:
        self._unlocked_until = self._clock() + (lock_minutes * 60 if lock_minutes else 10 ** 9)
