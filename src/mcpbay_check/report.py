"""Send the verdict to mcpbay.pro so the repository's badge shows it.

What is sent: ready / not ready, the code of the first failed check, the
checker version and the default branch name. Nothing from the repository's
code, logs or environment. The repository itself is identified by the CI
identity token, not by anything this program claims.
"""
from __future__ import annotations

import os

import httpx

from . import __version__

DEFAULT_ENDPOINT = "https://mcpbay.pro/api/check/results"


def send(token: str, ready: bool, failed: str | None, default_branch: str) -> dict:
    endpoint = os.environ.get("MCPBAY_CHECK_ENDPOINT", DEFAULT_ENDPOINT)
    body = {"result": "ready" if ready else "not_ready", "failed": failed,
            "checker": __version__, "default_branch": default_branch}
    resp = httpx.post(endpoint, json=body, timeout=20,
                      headers={"Authorization": f"Bearer {token}",
                               "User-Agent": f"mcpbay-check/{__version__}"})
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail")
        except ValueError:
            detail = None
        raise RuntimeError(f"mcpbay.pro answered {resp.status_code}"
                           + (f": {detail}" if detail else ""))
    return resp.json()
