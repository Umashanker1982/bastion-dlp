"""The methods the app window can call (window.pywebview.api.<name> in JavaScript).

Every method returns plain JSON-friendly data. The window never receives offsets into
the text (JavaScript counts characters differently from Python for emoji); it gets
ready-made segments: plain text pieces and redaction chips.
"""
from __future__ import annotations

import base64
import binascii
import threading
import time
from pathlib import Path, PurePath
from typing import Any

from bastion import __version__, feedback, guard, history, metrics, settings, vault
from bastion.types import Span

LIMIT_MS = 1000.0
SUPPORT_EMAIL = "singamsettishanker@gmail.com"
MAX_CHARS = 1_000_000  # about 150,000 words: beyond this the app asks to use a file instead


def _segments(text: str, spans: list[Span]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    pos = 0
    for s in spans:
        if s.start > pos:
            out.append({"t": text[pos:s.start]})
        out.append({"label": s.label.value, "orig": text[s.start:s.end], "source": s.source,
                    "confidence": round(s.confidence, 2), "reason": s.reason})
        pos = s.end
    if pos < len(text):
        out.append({"t": text[pos:]})
    return out


class Api:
    """Exposed to JavaScript. pywebview calls these from its own threads, so the
    engine is used under a lock (one redaction at a time; each takes milliseconds)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._engine: Any = None
        self._ready = threading.Event()
        self._error: str | None = None
        self._started = time.perf_counter()
        self._ready_ms: float | None = None
        self._window: Any = None            # set by main.py; private, so it is not exposed to the page
        self._doc: Any = None               # the opened document (in memory only)
        self._last: dict[str, Any] | None = None
        self._last_source = "typed"
        self._bench: dict[str, Any] = {"running": False}
        self._vault = vault.Vault()
        self._vault_availability: vault.Availability | None = None

    # ------------------------------------------------------------------ start-up
    def start_loading(self) -> None:
        """Load lists and model in the background; the window opens immediately."""
        threading.Thread(target=self._load, name="bastion-load", daemon=True).start()

    def _load(self) -> None:
        try:
            from bastion.engine import default_engine

            self._engine = default_engine()
            self._engine.user_allow = frozenset(feedback.allow_list())
            self._ready_ms = (time.perf_counter() - self._started) * 1000
        except Exception as exc:  # noqa: BLE001  (shown in the window, not a crash)
            self._error = f"{type(exc).__name__}: {exc}"
            metrics.error(f"start-up: {type(exc).__name__}")
        finally:
            self._ready.set()

    def status(self) -> dict[str, Any]:
        from bastion import gazetteer

        ready = self._ready.is_set() and self._engine is not None
        return {
            "version": __version__,
            "ready": ready,
            "error": self._error,
            "ready_ms": round(self._ready_ms) if self._ready_ms else None,
            "detectors": self._engine.detector_names if ready else [],
            "lists": gazetteer.default().sizes if ready else {},
            "lists_from": gazetteer.load_source,
            "guard_armed": guard.is_armed(),
            "guard_blocked": len(guard.blocked_attempts()),
            "limit_ms": LIMIT_MS,
        }

    # ------------------------------------------------------------------ redaction
    def redact(self, text: str, request_id: int = 0) -> dict[str, Any]:
        """Redact one text. request_id comes back unchanged, so the window can ignore
        answers to keystrokes that have since been overtaken by newer ones."""
        if not isinstance(text, str):
            return {"request_id": request_id, "error": "Text expected"}
        if len(text) > MAX_CHARS:
            return {"request_id": request_id, "error": f"Text too long ({len(text):,} characters). "
                    f"Use a file for anything over {MAX_CHARS:,} characters."}
        self._ready.wait()
        if self._engine is None:
            return {"request_id": request_id, "error": self._error or "Engine not available"}
        with self._lock:
            result = self._engine.run_long(text)
        counts: dict[str, int] = {}
        for s in result.spans:
            counts[s.label.value] = counts.get(s.label.value, 0) + 1
        words = len(text.split())
        metrics.record(result.elapsed_ms, words, len(result.spans))
        self._last = {"redacted": result.text, "words": words, "found": len(result.spans), "counts": counts,
                      "elapsed_ms": result.elapsed_ms}
        return {
            "request_id": request_id,
            "redacted": result.text,
            "segments": _segments(text, result.spans),
            "counts": counts,
            "found": len(result.spans),
            "words": words,
            "elapsed_ms": round(result.elapsed_ms, 2),
            "timings_ms": {k: round(v, 3) for k, v in result.timings_ms.items()},
            "limit_ms": LIMIT_MS,
            # how many times faster than the brief's limit per 500 words (the window shows
            # it only for texts of 500+ words, where the scaling is fair)
            "times_faster": round(LIMIT_MS / max(result.elapsed_ms * 500 / max(words, 1), 0.01))
            if words else None,
        }

    def sample(self) -> str:
        from bastion.cli import SAMPLE

        return SAMPLE

    # ------------------------------------------------------------------ offline guard
    def guard_test(self) -> dict[str, Any]:
        results = guard.self_test()
        return {
            "passed": all(r.blocked for r in results),
            "checks": [{"name": r.name, "target": r.target, "blocked": r.blocked, "detail": r.detail,
                        "ms": r.ms} for r in results],
            "log": str(guard.default_log_path()),
            "blocked_total": len(guard.blocked_attempts()),
        }

    # ------------------------------------------------------------------ files
    def open_file(self, name: str, data_b64: str) -> dict[str, Any]:
        """Read a dropped or chosen file. Its bytes come from the window as base64."""
        from bastion.documents import DocumentError, read_document

        try:
            data = base64.b64decode(data_b64, validate=True)
            doc = read_document(str(name), data)
        except (DocumentError, binascii.Error, ValueError) as exc:
            metrics.error(f"open file: {type(exc).__name__}")
            return {"error": str(exc) if isinstance(exc, DocumentError) else "The file could not be read."}
        self._doc = doc
        self._last_source = f"{doc.kind} file"
        return {"name": doc.name, "kind": doc.kind, "text": doc.text, "pages": doc.pages,
                "note": doc.note, "chars": len(doc.text), "can_save_docx": doc.kind == "docx"}

    def forget_file(self) -> None:
        """The user typed over or cleared the text: it is no longer the opened file."""
        self._doc = None
        self._last_source = "typed"

    def save(self, text: str, as_docx: bool = False) -> dict[str, Any]:
        """Ask where to save (native dialog), then write the redacted copy."""
        if self._window is None:
            return {"error": "Saving needs the app window."}
        import webview

        stem = PurePath(self._doc.name).stem if self._doc else "text"
        suffix = ".docx" if as_docx else ".txt"
        types = ("Word document (*.docx)",) if as_docx else ("Text file (*.txt)",)
        chosen = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=f"{stem}-redacted{suffix}",
                                                file_types=types)
        if not chosen:
            return {"cancelled": True}
        path = chosen if isinstance(chosen, str) else chosen[0]
        return self._save_to(path, text, as_docx)

    def _save_to(self, path: str, text: str, as_docx: bool = False) -> dict[str, Any]:
        from bastion.documents import DocumentError, redact_docx

        self._ready.wait()
        target = Path(path)
        try:
            if as_docx:
                if self._doc is None or self._doc.kind != "docx":
                    return {"error": "Open a .docx file first to save a redacted Word copy."}
                if target.suffix.lower() != ".docx":
                    target = target.with_suffix(".docx")
                with self._lock:
                    data, found = redact_docx(self._doc.data, self._engine)
                target.write_bytes(data)
                result = self.redact(self._doc.text)
            else:
                result = self.redact(text)
                if "error" in result:
                    return result
                target.write_text(result["redacted"], encoding="utf-8", newline="")
                found = result["found"]
        except (OSError, DocumentError) as exc:
            metrics.error(f"save: {type(exc).__name__}")
            return {"error": f"Could not save: {exc}"}
        self.record_export("saved")
        return {"saved": True, "path": str(target), "found": found, "kind": "docx" if as_docx else "txt"}

    # ------------------------------------------------------------------ history
    def record_export(self, action: str = "copied") -> dict[str, Any] | None:
        if not self._last:
            return None
        return history.add(self._last["redacted"], action=action, source=self._last_source,
                           words=self._last["words"], found=self._last["found"], counts=self._last["counts"],
                           elapsed_ms=self._last["elapsed_ms"])

    def history_list(self) -> dict[str, Any]:
        if not self._vault_open():
            return {"locked": True, **self.vault_status()}
        return {"enabled": history.enabled(), "entries": history.entries(), "path": str(history.history_path())}

    def history_clear(self) -> dict[str, Any]:
        if not self._vault_open():
            return {"locked": True, **self.vault_status()}
        history.clear()
        return self.history_list()

    def history_enable(self, on: bool) -> dict[str, Any]:
        if not self._vault_open():
            return {"locked": True, **self.vault_status()}
        history.set_enabled(bool(on))
        return self.history_list()

    # ------------------------------------------------------------------ vault lock
    def _availability(self) -> vault.Availability:
        if self._vault_availability is None or not self._vault_availability.available:
            self._vault_availability = vault.availability()
        return self._vault_availability

    def _protecting(self) -> bool:
        """The vault protects only when it is on AND the system can verify the owner.
        (If it cannot, a locked history could never be opened again.)"""
        return bool(settings.get("vault_enabled")) and self._availability().available

    def _vault_open(self) -> bool:
        if not self._protecting():
            return True
        return self._vault.is_unlocked(settings.get("lock_minutes"))

    def vault_status(self) -> dict[str, Any]:
        s = settings.load()
        a = self._availability()
        return {"enabled": s["vault_enabled"], "available": a.available, "method": a.method, "detail": a.detail,
                "protecting": self._protecting(), "unlocked": self._vault_open(), "lock_minutes": s["lock_minutes"]}

    def vault_unlock(self) -> dict[str, Any]:
        """Ask the operating system to confirm the owner (PIN or password). Bastion never sees it."""
        s = settings.load()
        if not s["vault_enabled"]:
            return {"result": "verified", **self.vault_status()}
        if not self._availability().available:
            return {"result": "unavailable", **self.vault_status()}
        result = self._vault.unlock(s["lock_minutes"])
        return {"result": result.value, **self.vault_status()}

    def vault_lock(self) -> dict[str, Any]:
        self._vault.lock()
        return self.vault_status()

    def vault_touch(self) -> bool:
        self._vault.touch(settings.get("lock_minutes"))
        return self._vault_open()

    # ------------------------------------------------------------------ settings
    def settings_get(self) -> dict[str, Any]:
        return {**settings.load(), "lock_choices": list(settings.LOCK_CHOICES), "vault": self.vault_status(),
                "allow_list": sorted(feedback.allow_list()) if self._vault_open() else None}

    def settings_set(self, changes: dict[str, Any]) -> dict[str, Any]:
        changes = dict(changes or {})
        # Turning the vault off, or making it lock less often, needs the owner first.
        current = settings.load()
        new_minutes = changes.get("lock_minutes", current["lock_minutes"])
        try:
            new_minutes = int(new_minutes)
        except (TypeError, ValueError):
            new_minutes = current["lock_minutes"]
        weakening = ("vault_enabled" in changes and not changes["vault_enabled"]) or (
            new_minutes != current["lock_minutes"]
            and (new_minutes == 0 or (current["lock_minutes"] and new_minutes > current["lock_minutes"])))
        if weakening and not self._vault_open():
            return {"locked": True, **self.settings_get()}
        if "lock_minutes" in changes:
            try:
                changes["lock_minutes"] = int(changes["lock_minutes"])
            except (TypeError, ValueError):
                changes.pop("lock_minutes")
        settings.update(**changes)
        return self.settings_get()

    # ------------------------------------------------------------------ feedback
    def feedback_never_redact(self, phrase: str) -> dict[str, Any]:
        items = feedback.never_redact(str(phrase))
        if self._engine is not None:
            self._engine.user_allow = frozenset(items)
        return {"allow_list": len(items)}

    def feedback_remove_allowed(self, phrase: str) -> dict[str, Any]:
        if not self._vault_open():
            return {"locked": True}
        items = feedback.remove_allowed(str(phrase))
        if self._engine is not None:
            self._engine.user_allow = frozenset(items)
        return self.settings_get()

    def feedback_report(self, kind: str, label: str, source: str, text: str) -> dict[str, Any]:
        if kind not in ("wrong_label", "missed"):
            return {"error": "Unknown feedback"}
        entry = feedback.report(kind, str(label), str(source), str(text))
        return {"saved": True, "shape": entry["shape"]}

    # ------------------------------------------------------------------ health and support
    def health(self) -> dict[str, Any]:
        return {**metrics.snapshot(), "guard_blocked": len(guard.blocked_attempts()), "feedback": feedback.summary()}

    def support_info(self) -> dict[str, Any]:
        return {"email": SUPPORT_EMAIL, "report": self.support_report()}

    def support_report(self) -> str:
        """A diagnostic report for the user to paste into an email. Numbers and settings
        only: no redacted or original text. Error messages are redacted first."""
        import os
        import platform

        from bastion import gazetteer

        h = metrics.snapshot()
        scrub = (lambda m: self._engine.run(m).text) if self._engine is not None else (lambda m: "[hidden]")
        st = self.status()
        lines = [
            f"Bastion {__version__} diagnostic report",
            f"Created: {time.strftime('%Y-%m-%d %H:%M')}",
            f"System: {platform.system()} {platform.release()} ({platform.machine()}), {os.cpu_count()} CPUs",
            f"Python: {platform.python_version()}",
            f"Engine: ready={st['ready']}, start-up {st['ready_ms']} ms, detectors {', '.join(st['detectors'])}",
            f"Lists: {gazetteer.default().sizes if st['ready'] else 'not loaded'} (from {st['lists_from']})",
            f"Offline Guard: armed={guard.is_armed()}, blocked attempts {len(guard.blocked_attempts())}",
            f"Vault Lock: {self.vault_status()}",
            f"Settings: {settings.load()}",
            f"Health since {h['since']}: {h['redactions']} redactions, {h['words']} words, avg {h['avg_ms']} ms, "
            f"p95 {h['p95_ms']} ms, slowest {h['max_ms']} ms, errors {h['errors']}",
            f"Feedback: {feedback.summary()}",
            "Recent errors (redacted):",
            *([f"  {scrub(e)}" for e in h["recent_errors"]] or ["  none"]),
            "",
            "This report contains no text you redacted. Bastion never sends it: you choose whether to email it.",
        ]
        return "\n".join(lines)


    # ------------------------------------------------------------------ redact 100 pages
    def benchmark_start(self, pages: int = 100) -> dict[str, Any]:
        if self._bench.get("running"):
            return self._bench
        pages = max(1, min(int(pages), 1000))
        self._bench = {"running": True, "done": 0, "total": pages, "words": 0, "found": 0, "elapsed_ms": 0.0}
        threading.Thread(target=self._benchmark, args=(pages,), name="bastion-bench", daemon=True).start()
        return self._bench

    def _benchmark(self, pages: int) -> None:
        from bastion.bench import pages as make_pages

        self._ready.wait()
        book = make_pages(pages)
        b = self._bench
        try:
            t0 = time.perf_counter()
            for i in range(0, pages, 10):  # batches of 10, so the window can show progress
                chunk = book[i:i + 10]
                with self._lock:
                    results = self._engine.run_many(chunk)
                b["done"] = min(pages, i + len(chunk))
                b["words"] += sum(len(p.split()) for p in chunk)
                b["found"] += sum(len(r.spans) for r in results)
                b["elapsed_ms"] = (time.perf_counter() - t0) * 1000
            secs = b["elapsed_ms"] / 1000
            b.update(pages_per_second=round(pages / secs, 1), words_per_second=round(b["words"] / secs),
                     ms_per_page=round(b["elapsed_ms"] / pages, 2),
                     limit_ms=pages * LIMIT_MS, times_faster=round(pages * LIMIT_MS / b["elapsed_ms"]))
        except Exception as exc:  # noqa: BLE001
            b["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            b["running"] = False

    def benchmark_status(self) -> dict[str, Any]:
        return dict(self._bench)
