"""Tiny REST client for the Azure AI Search preview APIs the lab uses.

The knowledge-graph features are public preview and mostly REST-first, so the scripts call REST
directly and print every request. Reading a run log therefore doubles as reading the API.
"""
from __future__ import annotations

import json
import time

import requests
from azure.identity import DefaultAzureCredential

API_VERSION = "2026-11-01-preview"
SEARCH_SCOPE = "https://search.azure.com/.default"

_credential = None
_tokens: dict[str, object] = {}


def credential():
    """Entra ID only: `az login` locally, managed identity when deployed."""
    global _credential
    if _credential is None:
        _credential = DefaultAzureCredential(exclude_interactive_browser_credential=True, process_timeout=60)
    return _credential


def bearer(scope: str = SEARCH_SCOPE) -> str:
    """Cache tokens until five minutes before expiry; each `az` call is a slow subprocess."""
    cached = _tokens.get(scope)
    if cached is None or cached.expires_on - time.time() < 300:
        for attempt in range(3):
            try:
                cached = _tokens[scope] = credential().get_token(scope)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(10)
    return cached.token


class SearchError(RuntimeError):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} from {url}\n{body}")
        self.status = status
        self.body = body


class Search:
    def __init__(self, endpoint: str, *, verbose: bool = True):
        self.endpoint = endpoint.rstrip("/")
        self.verbose = verbose

    def request(self, method: str, path: str, body: dict | None = None, *, ok=(200, 201, 204),
                api_version: str = API_VERSION, show_body: bool = True, if_match: str | None = None) -> dict | None:
        url = f"{self.endpoint}{path}"
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}api-version={api_version}"
        if self.verbose:
            print(f"   {method} {path}")
            if body is not None and show_body:
                print("   " + json.dumps(body, indent=2).replace("\n", "\n   "))
        for attempt in range(6):
            token = bearer()
            try:
                resp = requests.request(
                    method, url, json=body, timeout=300,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                             **({"If-Match": if_match} if if_match is not None else {})},
                )
            except requests.ConnectionError as exc:  # a dropped connection or DNS blip; worth another try
                if attempt == 5:
                    raise
                print(f"   ... {type(exc).__name__}, retrying in {2 ** (attempt + 1)}s")
                time.sleep(2 ** (attempt + 1))
                continue
            if resp.status_code in (429, 502, 503, 504) and attempt < 5:
                wait = float(resp.headers.get("Retry-After", 2 ** (attempt + 1)))
                print(f"   ... HTTP {resp.status_code}, retrying in {wait:.0f}s")
                time.sleep(wait)
                continue
            break
        if resp.status_code not in ok:
            raise SearchError(resp.status_code, resp.text, f"{method} {path}")
        if self.verbose:
            print(f"   <- HTTP {resp.status_code}")
        return resp.json() if resp.content else None

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def put(self, path, body, **kw):
        return self.request("PUT", path, body, **kw)

    def post(self, path, body, **kw):
        return self.request("POST", path, body, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, ok=(200, 204, 404), **kw)
