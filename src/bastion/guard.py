"""Offline Guard: Bastion's own process cannot reach the network.

Why: the brief requires 100% offline processing. Bastion's code never goes online,
but a privacy tool should not rely on "we didn't write that code": any library
(a model loader, an update check, telemetry) could try. The guard makes it impossible
for anything running inside Bastion, and proves it with a live self-test.

How: Python audit hooks (PEP 578). The interpreter calls the hook *before* every DNS
lookup, connection and outgoing packet, from any library, even code that bypasses or
replaces the `socket` module. Raising an error in the hook stops the operation before
any packet leaves. An audit hook cannot be removed once installed.

What is allowed: loopback only (127.0.0.0/8, ::1, "localhost") and local Unix
sockets, which never leave the computer and which the app window may need.

Proxies: many company computers run a proxy on the computer itself (Zscaler, a
corporate proxy) that forwards traffic to the internet. A connection to it looks
local, so the guard also switches off every proxy setting inside Bastion: the
*_PROXY environment variables, and the Windows registry and macOS system proxy that
Python's web libraries read. With no proxy, a request goes direct and is stopped at
its DNS lookup. (The self-test found this path on a machine with a local proxy.)
What is not affected: every other program on the computer stays online. The guard
seals Bastion, not the machine.

Threat model, honestly: this stops accidental or unexpected network use by code
inside Bastion (libraries, plug-ins, telemetry). It is not a sandbox against
deliberately malicious code already running in the same process, which could, for
example, start a separate program. For that, also add an operating-system firewall
rule for the Bastion app (see docs/OFFLINE_GUARD.md); the two together give defence in depth.
"""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

# Reserved test targets: none of them can ever reach a real service.
#   *.invalid      RFC 2606/6761: guaranteed never to resolve
#   192.0.2.1      RFC 5737 TEST-NET-1: documentation-only, never routed
#   example.com    RFC 2606: reserved by IANA for examples
SELF_TEST_TARGETS = (
    ("DNS lookup", "bastion-guard-test.invalid", 443),
    ("Direct connection to an IP address", "192.0.2.1", 443),
    ("Web connection (HTTPS)", "example.com", 443),
)

# Network tools a child process could use to get online.
NETWORK_PROGRAMS = {"curl", "wget", "powershell", "pwsh", "ssh", "scp", "sftp", "ftp", "nc", "ncat",
                    "netcat", "telnet", "bitsadmin", "certutil", "invoke-webrequest", "rsync"}

PROXY_VARS = ("http_proxy", "https_proxy", "all_proxy", "ftp_proxy", "ws_proxy", "wss_proxy")

# Libraries that honour these switches will not even try to go online.
OFFLINE_ENV = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1",
               "DO_NOT_TRACK": "1", "SPACY_WARNING_IGNORE": "W095"}


class GuardBlocked(ConnectionRefusedError):
    """Raised instead of a network operation. A ConnectionRefusedError, so libraries
    handle it like being offline instead of crashing."""


@dataclass(frozen=True)
class Attempt:
    time: float      # Unix time
    kind: str        # "DNS lookup", "connection", "outgoing packet", "network program"
    target: str      # "example.com:443"
    caller: str      # the code that tried, "module.py:123"


@dataclass(frozen=True)
class CheckResult:
    name: str
    target: str
    blocked: bool
    detail: str
    ms: float


class _State:
    armed = False
    installed = False
    log_path: Path | None = None
    attempts: list[Attempt] = []
    lock = threading.Lock()


_S = _State()


# ------------------------------------------------------------------------------------ helpers

def _is_local(host: object) -> bool:
    if host is None:
        return True  # getaddrinfo(None, port): a local address for a server
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    h = host.strip("[]").lower().split("%")[0]
    if h in ("localhost", "localhost.", "", "ip6-localhost"):
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return h.endswith(".localhost")


def _caller() -> str:
    """The first frame outside this module and the socket machinery: who tried."""
    f = sys._getframe(2)
    skip = (__file__, socket.__file__)
    while f is not None and (f.f_code.co_filename in skip or "importlib" in f.f_code.co_filename):
        f = f.f_back
    if f is None:
        return "unknown"
    return f"{Path(f.f_code.co_filename).name}:{f.f_lineno}"


def _block(kind: str, target: str) -> None:
    attempt = Attempt(time.time(), kind, target, _caller())
    with _S.lock:
        _S.attempts.append(attempt)
        path = _S.log_path
    if path is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(asdict(attempt)) + "\n")
        except OSError:
            pass  # logging must never break the guard
    raise GuardBlocked(f"Bastion Offline Guard blocked a {kind} to {target}")


# Every way Python can start another program. The audit arguments differ:
#   subprocess.Popen  (executable, args, cwd, env); on Windows executable is often None
#                     and args is one command-line string: "curl https://..."
#   os.system         (command,)            os.startfile (path, operation, ...)
#   os.spawn / os.exec / os.posix_spawn     (path, args, env)
PROGRAM_EVENTS = {"subprocess.Popen", "os.system", "os.startfile", "os.spawn", "os.exec", "os.posix_spawn"}


def _first_word(command: object) -> str:
    if isinstance(command, (list, tuple)):
        command = command[0] if command else ""
    if isinstance(command, bytes):
        command = command.decode("utf-8", "replace")
    text = str(command).strip()
    if text.startswith('"'):
        return text[1:].split('"', 1)[0]
    return text.split(" ", 1)[0] if text else ""


def _base(target: object) -> str:
    name = Path(str(target).replace("\\", "/")).name.lower()
    return name.removesuffix(".exe").removesuffix(".cmd").removesuffix(".bat")


def _program_names(event: str, args: tuple) -> set[str]:
    """Every name the program could go by: the executable path and the first word of
    the command line (they differ on Windows, and with a single command string)."""
    if event == "subprocess.Popen":
        names = {_base(_first_word(args[1]))}
        if args[0] is not None:
            names |= {_base(args[0]), _base(_first_word(args[0]))}
        return names
    if event == "os.system":
        return {_base(_first_word(args[0]))}
    return {_base(args[0])}


def _program_name(event: str, args: tuple) -> str:
    """The network program among those names, or the first name (for messages and tests)."""
    names = _program_names(event, args)
    return next((n for n in sorted(names) if n in NETWORK_PROGRAMS), sorted(names)[0])


def _address(addr: object) -> tuple[object, object] | None:
    """(host, port) for an internet address; None for a local (Unix) socket path."""
    if isinstance(addr, tuple) and len(addr) >= 2:
        return addr[0], addr[1]
    return None


# ------------------------------------------------------------------------------------ the hook

def _hook(event: str, args: tuple) -> None:
    if not _S.armed:
        return
    if event == "socket.getaddrinfo":
        host, port = args[0], args[1]
        if not _is_local(host):
            _block("DNS lookup", f"{host}:{port}" if port else str(host))
    elif event in ("socket.gethostbyname", "socket.gethostbyname_ex", "socket.gethostbyaddr"):
        if not _is_local(args[0]):
            _block("DNS lookup", str(args[0]))
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        addr = _address(args[1]) if len(args) > 1 else None
        if addr is not None and not _is_local(addr[0]):
            kind = "connection" if event == "socket.connect" else "outgoing packet"
            _block(kind, f"{addr[0]}:{addr[1]}")
    elif event in PROGRAM_EVENTS:
        program = _program_name(event, args)
        if program in NETWORK_PROGRAMS:
            _block("network program", program)


# ------------------------------------------------------------------------------------ public API

def _disable_proxies() -> None:
    for name in list(os.environ):  # also tool-specific ones (GLOBAL_AGENT_HTTPS_PROXY, ...)
        if name.lower().endswith("_proxy") and name.lower() != "no_proxy" or name.lower() in PROXY_VARS:
            os.environ.pop(name, None)
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"
    import urllib.request

    # Python reads proxies from the environment, the Windows registry and macOS
    # settings through these functions: make them all return "no proxy".
    def no_proxies() -> dict[str, str]:
        return {}

    urllib.request.getproxies = no_proxies  # type: ignore[assignment]
    for name in ("getproxies_environment", "getproxies_registry", "getproxies_macosx_sysconf"):
        if hasattr(urllib.request, name):
            setattr(urllib.request, name, no_proxies)
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))


def arm(log_path: Path | None = None) -> None:
    """Seal this process from the network. Safe to call more than once."""
    for k, v in OFFLINE_ENV.items():
        os.environ.setdefault(k, v)
    _disable_proxies()
    with _S.lock:
        if log_path is not None:
            _S.log_path = log_path
        if not _S.installed:
            sys.addaudithook(_hook)
            _S.installed = True
        _S.armed = True


def is_armed() -> bool:
    return _S.armed


def blocked_attempts() -> list[Attempt]:
    with _S.lock:
        return list(_S.attempts)


def default_log_path() -> Path:
    from bastion.paths import data_dir

    return data_dir() / "logs" / "offline-guard.jsonl"


def self_test(timeout: float = 1.0) -> list[CheckResult]:
    """Try to reach three reserved test addresses and report what happened.

    The targets can never reach a real service even without the guard (see
    SELF_TEST_TARGETS), so the test is harmless on any computer. With the guard
    armed, every attempt must be stopped by the guard itself, before the network."""
    if not _S.armed:
        return [CheckResult(n, f"{h}:{p}", False, "The guard is not armed", 0.0) for n, h, p in SELF_TEST_TARGETS]
    results = []
    for name, host, port in SELF_TEST_TARGETS:
        t = time.perf_counter()
        try:
            if name.startswith("DNS"):
                socket.getaddrinfo(host, port)
            elif name.startswith("Direct"):
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(timeout)
                    s.connect((host, port))
            else:
                import urllib.request

                urllib.request.urlopen(f"https://{host}/", timeout=timeout).close()
            blocked, detail = False, "The connection was NOT blocked"
        except GuardBlocked as exc:
            blocked, detail = True, str(exc)
        except Exception as exc:  # noqa: BLE001
            reason = getattr(exc, "reason", None)
            if isinstance(reason, GuardBlocked):  # urllib wraps the error
                blocked, detail = True, str(reason)
            else:
                blocked, detail = False, f"Failed for another reason ({type(exc).__name__}), not the guard"
        results.append(CheckResult(name, f"{host}:{port}", blocked, detail, round((time.perf_counter() - t) * 1000, 2)))
    return results


def _disarm_for_tests() -> None:
    """Tests only: the hook stays installed (it cannot be removed) but lets traffic pass."""
    _S.armed = False
