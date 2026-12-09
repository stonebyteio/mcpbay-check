"""Results of the checks: what failed, why, and where the fix is described."""
from __future__ import annotations

from dataclasses import dataclass, field

DOCS = "https://mcpbay.pro/docs"

# Every code a check can fail with, and the docs section that explains the fix.
# The codes match the ones the MCPBay cabinet shows for a failed build, so the
# same anchor explains the same problem in both places.
DOCS_LINKS: dict[str, str] = {
    "dockerfile_not_found": f"{DOCS}/build-errors.html#build-fail-dockerfile_not_found",
    "dockerfile_ambiguous": f"{DOCS}/server-requirements.html#dockerfile",
    "dockerfile_invalid": f"{DOCS}/build-errors.html#build-fail-dockerfile_invalid",
    "build_context_unsafe": f"{DOCS}/build-errors.html#build-fail-build_context_unsafe",
    "manifest_invalid": f"{DOCS}/mcpbay-json.html",
    "build_failed": f"{DOCS}/build-errors.html#build-fail-build_failed",
    "server_crashed": f"{DOCS}/build-errors.html#build-fail-server_crashed",
    "server_unreachable": f"{DOCS}/build-errors.html#build-fail-server_unreachable",
    "probe_failed": f"{DOCS}/build-errors.html#build-fail-probe_failed",
    "no_tools": f"{DOCS}/server-requirements.html#server",
    "placeholder_keys": f"{DOCS}/secrets-and-user-keys.html",
}


@dataclass
class Finding:
    check: str          # short name of the step, e.g. "Dockerfile"
    ok: bool
    message: str
    code: str | None = None      # failure / warning code (see DOCS_LINKS)
    warning: bool = False        # ok=True but worth reading
    file: str | None = None      # repo-relative file the finding is about
    details: str | None = None   # e.g. the last lines of a log

    @property
    def docs(self) -> str | None:
        return DOCS_LINKS.get(self.code or "")


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    dockerfile: str | None = None
    manifest: str | None = None
    tools: list[str] = field(default_factory=list)

    def add(self, finding: Finding) -> Finding:
        self.findings.append(finding)
        return finding

    @property
    def ready(self) -> bool:
        return all(f.ok for f in self.findings)

    @property
    def first_failure(self) -> Finding | None:
        return next((f for f in self.findings if not f.ok), None)
