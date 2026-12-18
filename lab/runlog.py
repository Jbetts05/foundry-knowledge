"""Run log: everything a script prints is also saved to runs/<script>.log.

The logs are the "show your working" part of the lab. Read them to see exactly what each step
did without having to re-run it. Subscription, tenant and principal IDs and email addresses are
masked in the saved copy (see lab/redact.py); the console shows them unmasked.
"""
from __future__ import annotations

import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from .redact import redact
from .state import RUNS

_console = sys.stdout


class _Tee:
    def __init__(self, console, logfile):
        self.console, self.logfile = console, logfile

    def write(self, text):
        self.console.write(text)
        self.logfile.write(redact(text))
        return len(text)

    def flush(self):
        self.console.flush()
        self.logfile.flush()


def console(text: str) -> None:
    """Print to the screen only; never saved to the run log."""
    try:
        print(text, file=_console, flush=True)
    except UnicodeEncodeError:
        enc = getattr(_console, "encoding", None) or "utf-8"
        print(text.encode(enc, errors="replace").decode(enc, errors="replace"), file=_console, flush=True)


@contextmanager
def run(name: str, summary: str, append: bool = False):
    """Wrap a script's main body. Usage: `with run("03_upload_corpus", "Upload corpus") as log:`

    append=True adds this run after the existing log (for partial re-runs) instead of replacing it.
    """
    global _console
    RUNS.mkdir(exist_ok=True)
    path = RUNS / f"{name}.log"
    started = time.time()
    with open(path, "a" if append and path.exists() else "w", encoding="utf-8") as fh:
        original = _console = sys.stdout
        sys.stdout = _Tee(original, fh)
        try:
            if fh.tell():
                print()
            print(f"# {name}: {summary}")
            print(f"# started {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
            yield
            print(f"\n# finished OK in {time.time() - started:.1f}s")
        except BaseException as exc:  # log the failure, then let it propagate
            print(f"\n# FAILED after {time.time() - started:.1f}s: {type(exc).__name__}: {exc}")
            raise
        finally:
            sys.stdout = original


def step(title: str) -> None:
    print(f"\n== {title}")


def note(text: str) -> None:
    """Teaching commentary: why the next thing happens."""
    print(f"   -> {text}")
