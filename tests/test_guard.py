"""Offline Guard: Bastion's process cannot reach the network, by any route.

Each test runs in a fresh Python process (the guard cannot be removed once armed,
and that is the point). Every address used is reserved and can never reach a real
service: *.invalid (never resolves), 192.0.2.1 (TEST-NET-1, never routed) and
example.com (reserved by IANA). So even a failing test sends nothing anywhere real.
"""
import json
import subprocess
import sys
import textwrap

import pytest

from bastion import guard


def run_armed(code: str, tmp_path, env_extra=None) -> subprocess.CompletedProcess:
    script = textwrap.dedent("""
        import json, sys
        from bastion import guard
        guard.arm(guard.default_log_path())
        def blocked(fn):
            try:
                fn()
            except guard.GuardBlocked:
                return True
            except Exception as exc:
                reason = getattr(exc, "reason", None)
                return isinstance(reason, guard.GuardBlocked)
            return False
    """) + textwrap.dedent(code)
    import os

    # Windows needs SYSTEMROOT and PATH intact for sockets to work at all: keep the real environment.
    env = {**os.environ, "BASTION_HOME": str(tmp_path), **(env_extra or {})}
    return subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=120)


def last_json(proc):
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_self_test_blocks_all_three(tmp_path):
    out = last_json(run_armed("""
        print(json.dumps([r.blocked for r in guard.self_test()]))
    """, tmp_path))
    assert out == [True, True, True]


def test_bypass_attempts_are_all_blocked(tmp_path):
    out = last_json(run_armed("""
        import importlib, socket, _socket, http.client, urllib.request, subprocess
        results = {}
        results["reloaded socket module"] = blocked(
            lambda: importlib.reload(socket).create_connection(("192.0.2.1", 443), timeout=0.5))
        results["raw _socket"] = blocked(
            lambda: _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM).connect(("192.0.2.1", 443)))
        results["http.client"] = blocked(
            lambda: http.client.HTTPSConnection("example.com", timeout=0.5).request("GET", "/"))
        results["urllib"] = blocked(lambda: urllib.request.urlopen("https://example.com/", timeout=0.5))
        results["UDP packet"] = blocked(
            lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("192.0.2.1", 53)))
        try:
            v6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        except OSError:
            results["IPv6"] = "no IPv6 on this computer"
        else:
            results["IPv6"] = blocked(lambda: v6.connect(("2001:db8::1", 443)))  # RFC 3849 documentation range
        results["DNS by name"] = blocked(lambda: socket.gethostbyname("bastion-guard-test.invalid"))
        results["network program"] = blocked(lambda: subprocess.run(["curl", "https://example.com"]))
        print(json.dumps(results))
    """, tmp_path))
    failed = {k: v for k, v in out.items() if not (v is True or v == "no IPv6 on this computer")}
    assert not failed, f"not blocked: {failed}"


def test_proxy_settings_cannot_be_used_as_a_way_out(tmp_path):
    out = last_json(run_armed("""
        import os, urllib.request
        print(json.dumps({
            "proxies": urllib.request.getproxies(),
            "env": [k for k in os.environ if k.lower().endswith("_proxy") and k.lower() != "no_proxy"],
            "blocked": blocked(lambda: urllib.request.urlopen("https://example.com/", timeout=0.5)),
        }))
    """, tmp_path, {"HTTPS_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}))
    assert out == {"proxies": {}, "env": [], "blocked": True}


def test_loopback_still_works(tmp_path):
    """The app window may talk to itself on 127.0.0.1: that never leaves the computer."""
    out = last_json(run_armed("""
        import socket
        server = socket.create_server(("127.0.0.1", 0))
        port = server.getsockname()[1]
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        conn, _ = server.accept()
        client.sendall(b"ping")
        print(json.dumps(conn.recv(4).decode()))
    """, tmp_path))
    assert out == "ping"


def test_redaction_works_with_the_guard_armed(tmp_path):
    """Nothing in the pipeline (lists, spaCy model, judge) needs the network."""
    out = last_json(run_armed("""
        from bastion import redact
        text = redact("Rahul Sharma moved to Hyderabad.")
        print(json.dumps({"text": text, "attempts": len(guard.blocked_attempts())}))
    """, tmp_path))
    assert out == {"text": "[NAME] moved to [ADDRESS].", "attempts": 0}


def test_blocked_attempts_are_logged_with_the_caller(tmp_path):
    run_armed("""
        blocked(lambda: __import__("socket").getaddrinfo("bastion-guard-test.invalid", 443))
    """, tmp_path)
    lines = (tmp_path / "data" / "logs" / "offline-guard.jsonl").read_text().splitlines()
    entry = json.loads(lines[-1])
    assert entry["kind"] == "DNS lookup" and entry["target"] == "bastion-guard-test.invalid:443"
    assert entry["caller"].startswith("<string>:")


@pytest.mark.parametrize("event,args,program", [
    ("subprocess.Popen", ("/usr/bin/curl", ["curl", "x"], None, None), "curl"),           # Linux, macOS
    ("subprocess.Popen", (None, "curl https://example.com", None, None), "curl"),          # Windows
    ("subprocess.Popen", (None, '"C:\\Windows\\System32\\curl.exe" -s x', None, None), "curl"),
    ("subprocess.Popen", (None, ["powershell.exe", "-c", "iwr"], None, None), "powershell"),
    ("os.system", ("wget https://example.com",), "wget"),
    ("os.startfile", ("C:\\tools\\ssh.exe", None), "ssh"),
])
def test_program_names_on_every_platform(event, args, program):
    assert guard._program_name(event, args) == program


def test_starting_a_network_program_is_blocked_with_a_clear_reason(tmp_path):
    out = last_json(run_armed("""
        import subprocess, os
        r = {}
        r["list"] = blocked(lambda: subprocess.run(["curl", "https://example.com"]))
        r["string"] = blocked(lambda: subprocess.run("curl https://example.com", shell=False))
        r["os.system"] = blocked(lambda: os.system("curl https://example.com"))
        print(json.dumps(r))
    """, tmp_path))
    assert out == {"list": True, "string": True, "os.system": True}


@pytest.mark.parametrize("host,local", [
    ("127.0.0.1", True), ("::1", True), ("localhost", True), ("app.localhost", True), (None, True),
    ("10.0.0.5", False), ("192.0.2.1", False), ("example.com", False), ("2001:db8::1", False),
])
def test_what_counts_as_local(host, local):
    assert guard._is_local(host) is local


def test_self_test_refuses_to_run_unarmed():
    if guard.is_armed():
        pytest.skip("guard armed in this process")
    assert all(not r.blocked and "not armed" in r.detail for r in guard.self_test())
