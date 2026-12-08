"""Run Microsoft's Foundry IQ skills CLIs (topic graph builder and friends) from the lab scripts.

The topic graph is built by a native tool that ships with the Foundry IQ skills plugin in
github.com/microsoft/GitHub-Copilot-for-Azure (plugins/foundry-iq-skills). We fetch that folder at
a pinned commit into .cache/, and the plugin's own bootstrap installs its Python runtime into an
isolated venv under .cache/runtimes. Nothing is installed globally.

Set FOUNDRY_IQ_PLUGIN to an existing plugin folder to skip the download.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .state import ROOT

REPO = "https://github.com/microsoft/GitHub-Copilot-for-Azure.git"
COMMIT = "82c49035a09f67d61ea3bc3a5f088b13c595a52a"
PLUGIN_PATH = "plugins/foundry-iq-skills"
CACHE = ROOT / ".cache"


class CliError(RuntimeError):
    def __init__(self, code: int, result: dict | None, output: str):
        message = (result or {}).get("error") or (result or {}).get("message") or output[-1500:]
        super().__init__(f"exit {code}: {message}")
        self.result = result or {}


def _git(*args: str) -> None:
    subprocess.run(["git", *args], check=True, stdout=subprocess.DEVNULL)


def plugin_root() -> Path:
    if os.environ.get("FOUNDRY_IQ_PLUGIN"):
        return Path(os.environ["FOUNDRY_IQ_PLUGIN"]).resolve()
    clone = CACHE / "GitHub-Copilot-for-Azure"
    root = clone / PLUGIN_PATH
    if not (root / "graph" / "runtime" / "bootstrap.py").exists():
        print(f"   git clone --sparse {REPO} ({PLUGIN_PATH} @ {COMMIT[:12]})")
        if clone.exists():
            shutil.rmtree(clone)
        _git("clone", "--quiet", "--filter=blob:none", "--no-checkout", "--sparse", REPO, str(clone))
        _git("-C", str(clone), "sparse-checkout", "set", PLUGIN_PATH)
        _git("-C", str(clone), "-c", "advice.detachedHead=false", "checkout", "--quiet", COMMIT)
    return root


def _env() -> dict:
    env = dict(os.environ)
    env.setdefault("FOUNDRY_IQ_RUNTIME_CACHE", str(CACHE / "runtimes"))
    return env


def _python() -> str:
    """The plugin needs Python 3.12-3.14 with venv; the lab's own interpreter qualifies."""
    return os.environ.get("FOUNDRY_IQ_PYTHON") or sys.executable


def setup(domain: str) -> dict:
    out = subprocess.run([_python(), "-I", str(plugin_root() / "graph" / "runtime" / "bootstrap.py"), "setup", domain],
                         env=_env(), capture_output=True, text=True, encoding="utf-8")
    if out.returncode:
        raise CliError(out.returncode, None, out.stdout + out.stderr)
    return json.loads(out.stdout.strip().splitlines()[-1])


def cli(domain: str, entry: str, *args: str, show: str | None = None) -> dict:
    """Run `<entry> --json <args>` inside the plugin runtime and return its JSON result.

    `show` is the command line to print instead of the full one (the global flags are long).
    """
    cmd = [_python(), "-I", str(plugin_root() / "graph" / "runtime" / "bootstrap.py"), "run", domain, entry, *args]
    print(f"   $ {show or ' '.join([entry, *args])}", flush=True)
    out = subprocess.run(cmd, env=_env(), capture_output=True, text=True, encoding="utf-8")
    text = out.stdout.strip()
    result = None
    start = text.find("{")
    if start >= 0:
        try:
            result = json.loads(text[start:])
        except json.JSONDecodeError:
            result = None
    if out.returncode or result is None:
        raise CliError(out.returncode, result, out.stdout + out.stderr)
    return result
