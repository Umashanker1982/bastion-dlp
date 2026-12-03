# Offline Guard

The brief requires Bastion to work **100% offline**. Bastion's own code never uses the
network, but a privacy tool should not rely on "we didn't write that code": any
library it loads (a model loader, an update check, telemetry) could try. The Offline
Guard makes that impossible for anything running inside Bastion, and proves it live.

## Try it

```bash
uv run bastion --guard-test
```

```
  BLOCKED      DNS lookup                           bastion-guard-test.invalid:443     1.50 ms
  BLOCKED      Direct connection to an IP address   192.0.2.1:443                      0.14 ms
  BLOCKED      Web connection (HTTPS)               example.com:443                    0.54 ms

PASS: Bastion cannot reach the network. Other programs on this computer are not affected.
```

The three targets are reserved and can never reach a real service, even without the guard:

| Target | Why it is safe |
|---|---|
| `bastion-guard-test.invalid` | `.invalid` is reserved by RFC 2606 / RFC 6761 and never resolves |
| `192.0.2.1` | TEST-NET-1 (RFC 5737), for documentation only, never routed |
| `example.com` | Reserved by IANA (RFC 2606) for examples |

## How it works

1. **Audit hooks (PEP 578).** When Bastion starts, it installs a Python audit hook. The
   interpreter calls it *before* every DNS lookup (`socket.getaddrinfo`,
   `gethostbyname`, ...), every connection (`socket.connect`), every outgoing packet
   (`socket.sendto`, `sendmsg`) and every new program (`subprocess.Popen`), from any
   library. The hook stops anything that is not local, before a single packet leaves.
   - It works below the `socket` module, so reloading, replacing or bypassing `socket`
     (even using the internal `_socket` module) does not help.
   - An audit hook cannot be removed once installed.
2. **Proxies switched off.** Many company computers run a proxy on the computer itself
   (Zscaler, a corporate proxy) that forwards traffic to the internet. A connection to
   it looks local. So the guard also removes every `*_PROXY` setting inside Bastion and
   makes Python ignore the Windows registry and macOS system proxy. The self-test found
   exactly this path on a machine with a local proxy, before the fix.
3. **Network programs refused.** Starting `curl`, `wget`, `powershell`, `ssh` and
   similar tools from inside Bastion is blocked, whichever way it is started
   (`subprocess`, `os.system`, `os.startfile`, `os.spawn*`, `os.exec*`, `posix_spawn`).
   Windows reports a new program differently from macOS and Linux (as one command-line
   string), which the first Windows test run caught; both forms are checked.
4. **Offline switches set** for libraries that support them (`HF_HUB_OFFLINE`,
   `TRANSFORMERS_OFFLINE`, `DO_NOT_TRACK`).

**Allowed:** loopback (`127.0.0.0/8`, `::1`, `localhost`) and local Unix sockets, which
never leave the computer and which the app window may use.

**Not affected:** every other program on the computer. The guard seals Bastion, not the
machine, so your browser, email and chat stay online.

**Log:** every blocked attempt is recorded with the time, the target and the line of code
that tried, in the app's data folder (`logs/offline-guard.jsonl`, `%LOCALAPPDATA%\Bastion\data`
on Windows). Nothing is ever sent anywhere.

## Tested

`tests/test_guard.py` runs on Windows, macOS and Linux in CI. Each test starts a fresh
Python process with the guard armed and checks that these are all blocked: the self-test,
a reloaded `socket` module, the raw `_socket` module, `http.client`, `urllib`, a UDP
packet, IPv6, a DNS lookup by name, starting `curl`, and a request through a configured
proxy. It also checks that loopback still works, that redaction works with the guard on
(nothing in the pipeline needs the network) and that attempts are logged.

## Threat model

The guard stops accidental or unexpected network use by code inside Bastion: libraries,
plug-ins, telemetry, model downloads. It is not a sandbox against deliberately malicious
code already running in the same process, which could, for example, change the guard's
own state. For defence in depth, also block the installed app at the operating-system
level:

- **Windows** (PowerShell as administrator; use the folder you extracted Bastion to):
  `New-NetFirewallRule -DisplayName "Bastion: block outbound" -Direction Outbound -Program "$HOME\Documents\Bastion\Bastion.exe" -Action Block`
- **macOS:** a per-app rule in an application firewall such as LuLu (free, open source) or Little Snitch.
- **Linux:** start it without a network: `unshare --net --map-root-user ./Bastion/Bastion` or `firejail --net=none ./Bastion/Bastion`.

Apply these to the downloadable app ([INSTALL.md](INSTALL.md)), not to `python`, which other programs also use.
