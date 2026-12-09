"""What CI we run in, whether this run is on the default branch, and the
CI-issued identity token that proves to mcpbay.pro which repository the result
belongs to. No secrets are involved: GitHub and GitLab sign the token
themselves, and it is only good for mcpbay.pro (its audience)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

import httpx

AUDIENCE = "https://mcpbay.pro"
GITLAB_TOKEN_VAR = "MCPBAY_ID_TOKEN"

_REPORTING_GITHUB_EVENTS = {"push", "workflow_dispatch", "schedule"}
_REPORTING_GITLAB_SOURCES = {"push", "web", "schedule", "api", "trigger", "pipeline"}


@dataclass
class CiContext:
    provider: str | None          # "github" | "gitlab" | None (local run)
    branch: str | None = None
    default_branch: str | None = None
    event: str | None = None

    @property
    def on_default_branch(self) -> bool:
        return bool(self.branch and self.default_branch and self.branch == self.default_branch)

    @property
    def reportable(self) -> bool:
        """Results go to the badge only from the default branch, never from a
        merge request / pull request: the badge shows the state of the code
        people get, not of a proposal."""
        if not self.on_default_branch:
            return False
        if self.provider == "github":
            return self.event in _REPORTING_GITHUB_EVENTS
        if self.provider == "gitlab":
            return self.event in _REPORTING_GITLAB_SOURCES
        return False


def detect(env: dict[str, str] | None = None) -> CiContext:
    env = os.environ if env is None else env
    if env.get("GITHUB_ACTIONS") == "true":
        default = None
        path = env.get("GITHUB_EVENT_PATH")
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    default = (json.load(fh).get("repository") or {}).get("default_branch")
            except (OSError, ValueError):
                default = None
        ref = env.get("GITHUB_REF", "")
        branch = ref.removeprefix("refs/heads/") if ref.startswith("refs/heads/") else None
        return CiContext("github", branch, default, env.get("GITHUB_EVENT_NAME"))
    if env.get("GITLAB_CI") == "true":
        return CiContext("gitlab", env.get("CI_COMMIT_BRANCH") or None,
                         env.get("CI_DEFAULT_BRANCH") or None, env.get("CI_PIPELINE_SOURCE"))
    return CiContext(None)


class TokenUnavailable(Exception):
    pass


def id_token(ctx: CiContext, env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    if ctx.provider == "github":
        url = env.get("ACTIONS_ID_TOKEN_REQUEST_URL")
        req = env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
        if not url or not req:
            raise TokenUnavailable(
                "Add `permissions: id-token: write` to the job so the check can update "
                "your MCPBay badge.")
        resp = httpx.get(url, params={"audience": AUDIENCE},
                         headers={"Authorization": f"Bearer {req}"}, timeout=20)
        resp.raise_for_status()
        value = resp.json().get("value")
        if not value:
            raise TokenUnavailable("GitHub returned no identity token.")
        return value
    if ctx.provider == "gitlab":
        value = env.get(GITLAB_TOKEN_VAR)
        if not value:
            raise TokenUnavailable(
                f"The job has no {GITLAB_TOKEN_VAR}. Use the MCPBay component, or add "
                f"`id_tokens: {GITLAB_TOKEN_VAR}: {{aud: {AUDIENCE}}}` to the job.")
        return value
    raise TokenUnavailable("Not running in GitHub Actions or GitLab CI.")


# --- output -----------------------------------------------------------------

def _gh_escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def annotate(ctx: CiContext, level: str, title: str, message: str,
             file: str | None = None) -> None:
    """A GitHub annotation (shown on the run and the commit); plain text elsewhere."""
    if ctx.provider == "github":
        props = f"title={_gh_escape(title)}"
        if file:
            props = f"file={file}," + props
        print(f"::{level} {props}::{_gh_escape(message)}", flush=True)


def group_start(ctx: CiContext, title: str) -> None:
    if ctx.provider == "github":
        print(f"::group::{title}", flush=True)
    elif ctx.provider == "gitlab":
        print(f"\x1b[0Ksection_start:{_now()}:mcpbay_{_slug(title)}[collapsed=true]\r"
              f"\x1b[0K{title}", flush=True)


def group_end(ctx: CiContext, title: str) -> None:
    if ctx.provider == "github":
        print("::endgroup::", flush=True)
    elif ctx.provider == "gitlab":
        print(f"\x1b[0Ksection_end:{_now()}:mcpbay_{_slug(title)}\r\x1b[0K", flush=True)


def write_summary(markdown: str, env: dict[str, str] | None = None) -> None:
    env = os.environ if env is None else env
    path = env.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(markdown + "\n")


def _now() -> int:
    import time
    return int(time.time())


def _slug(text: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in text.lower())[:40]
