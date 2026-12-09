"""mcpbay-check: will this repository build and start on MCPBay hosting?

    mcpbay-check [FOLDER] [--dockerfile PATH] [--static-only]

Runs from the repository root. FOLDER is the server folder in a monorepo
(the repository root by default). Exit code: 0 ready, 1 not ready, 2 the check
itself could not run (for example, no docker).
"""
from __future__ import annotations

import argparse
import json
import os
import posixpath
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, ci, container, probe, report
from .dockerfile import DockerfileError, effective_command
from .findings import Finding, Report
from .manifest import ManifestError, paths_for, validate
from .repo import ChoiceError, choose_dockerfile, escaping_symlinks, list_files

PLACEHOLDER = "mcpbay-check-placeholder"
# Errors that mean "nothing listens yet": keep waiting until the start timeout.
_NOT_LISTENING = {"connection refused", "no answer in time", "connection closed without an answer"}


def _repo_root(start: Path) -> Path:
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=start,
                             capture_output=True, text=True, timeout=20)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip())
    except OSError:
        pass
    return start


# --- static checks ----------------------------------------------------------

def static_checks(root: Path, folder: str, explicit: str | None, rep: Report) -> None:
    bad_links = escaping_symlinks(root)
    if bad_links:
        rep.add(Finding("Repository", False,
                        "Symlinks point outside the repository: " + ", ".join(bad_links[:10]),
                        code="build_context_unsafe", file=bad_links[0]))
    else:
        rep.add(Finding("Repository", True, "No symlinks point outside the repository."))

    files = list_files(root)
    try:
        dockerfile = choose_dockerfile(root, files, folder, explicit)
    except ChoiceError as exc:
        extra = ""
        if exc.candidates:
            extra = " Found: " + ", ".join(exc.candidates[:10])
        rep.add(Finding("Dockerfile", False, str(exc) + extra, code=exc.code))
        return
    rep.dockerfile = dockerfile
    rep.add(Finding("Dockerfile", True, f"{dockerfile} will be built."))

    text = (root / dockerfile).read_text(encoding="utf-8", errors="replace")
    try:
        argv = effective_command(text)
        rep.add(Finding("CMD / ENTRYPOINT", True, "Exec form: " + json.dumps(argv)))
    except DockerfileError as exc:
        rep.add(Finding("CMD / ENTRYPOINT", False, str(exc), code="dockerfile_invalid",
                        file=dockerfile))

    for candidate in paths_for(dockerfile):
        if (root / candidate).is_file():
            rep.manifest = candidate
            break
    if rep.manifest is None:
        rep.add(Finding("mcpbay.json", True,
                        "No mcpbay.json: the server declares no keys. Fine if it needs none."))
        return
    try:
        env, tools = validate((root / rep.manifest).read_text(encoding="utf-8"))
    except (ManifestError, UnicodeDecodeError) as exc:
        rep.add(Finding("mcpbay.json", False, f"{rep.manifest}: {exc}",
                        code="manifest_invalid", file=rep.manifest))
        return
    parts = [f"{len(env)} variable(s)"]
    if tools is not None:
        parts.append(f"{len(tools)} declared tool(s)")
    rep.add(Finding("mcpbay.json", True, f"{rep.manifest} is valid: " + ", ".join(parts) + "."))


# --- build and run ----------------------------------------------------------

def _server_env(root: Path, rep: Report) -> tuple[dict[str, str], list[str]]:
    """Values for the server-wide keys the server declares as required.

    On MCPBay these come from the Environment secrets you enter once. Here they
    come from the CI environment when a variable of the same name is set, and a
    placeholder otherwise. Per-user keys are never passed: the server must
    start without them.
    """
    if not rep.manifest:
        return {}, []
    env_spec, _ = validate((root / rep.manifest).read_text(encoding="utf-8"))
    values: dict[str, str] = {}
    placeholders: list[str] = []
    for item in env_spec:
        if item["scope"] != "server":
            continue
        name = item["name"]
        if os.environ.get(name):
            values[name] = os.environ[name]
        elif item["isRequired"]:
            values[name] = PLACEHOLDER
            placeholders.append(name)
    return values, placeholders


def runtime_checks(root: Path, rep: Report, ctx: ci.CiContext, build_timeout: int,
                   start_timeout: int) -> None:
    dockerfile = rep.dockerfile
    assert dockerfile
    context_dir = str(root / (posixpath.dirname(dockerfile) or "."))
    ci.group_start(ctx, "docker build")
    result = container.build(context_dir, str(root / dockerfile), build_timeout,
                             echo=lambda line: print(line, flush=True))
    ci.group_end(ctx, "docker build")
    if not result.ok:
        rep.add(Finding("Build", False,
                        "docker build failed. The build sees only the folder that holds "
                        "the Dockerfile.", code="build_failed", file=dockerfile,
                        details=result.log_tail))
        container.cleanup(None, result.image)
        return
    rep.add(Finding("Build", True, f"Image built in {result.seconds:.0f} s."))

    cid: str | None = None
    try:
        env, placeholders = _server_env(root, rep)
        if placeholders:
            rep.add(Finding("Keys", True,
                            "Started with placeholder values for " + ", ".join(placeholders)
                            + ". Set CI variables with these names to use real ones.",
                            code="placeholder_keys", warning=True))
        cid = container.run(result.image, env)
        port = container.mapped_port(cid)
        url = f"http://{container.published_host()}:{port}/mcp"
        _wait_and_probe(cid, url, rep, start_timeout)
    except container.DockerError as exc:
        rep.add(Finding("Start", False, f"The container did not start: {exc}",
                        code="server_crashed"))
    finally:
        container.cleanup(cid, result.image)


def _wait_and_probe(cid: str, url: str, rep: Report, start_timeout: int) -> None:
    deadline = time.monotonic() + start_timeout
    last_error = "no answer"
    protocol_errors = 0
    while time.monotonic() < deadline:
        running, code, oom = container.state(cid)
        if not running:
            why = ("it ran out of memory (the limit is 512 MB)" if oom
                   else f"it exited with code {code}")
            rep.add(Finding("Start", False,
                            f"The server stopped right after it started: {why}. If it asks "
                            "for a key, it must start without one and read keys only when "
                            "a tool is called.", code="server_crashed",
                            details=container.logs(cid)))
            return
        try:
            tools = probe.run_list_tools(url, timeout=10)
        except BaseException as exc:  # noqa: BLE001 - any failure is a finding
            if isinstance(exc, KeyboardInterrupt):
                raise
            last_error = probe.describe(exc)
            if last_error not in _NOT_LISTENING:
                protocol_errors += 1
                if protocol_errors >= 3:
                    rep.add(Finding("MCP", False,
                                    f"The server answers, but the MCP handshake at /mcp "
                                    f"failed: {last_error}", code="probe_failed",
                                    details=container.logs(cid)))
                    return
            time.sleep(2)
            continue
        rep.add(Finding("Start", True, "The server started with PORT and no keys."))
        rep.tools = tools
        if tools:
            rep.add(Finding("MCP", True, f"Handshake at /mcp works, {len(tools)} tool(s): "
                            + ", ".join(tools[:15]) + (" …" if len(tools) > 15 else "")))
        else:
            rep.add(Finding("MCP", True, "Handshake at /mcp works, but tools/list is empty. "
                            "List tools without keys, or declare them in mcpbay.json.",
                            code="no_tools", warning=True))
        return
    rep.add(Finding("Start", False,
                    f"The server did not answer at /mcp within {start_timeout} s "
                    f"({last_error}). It must listen on the port from the PORT variable "
                    f"({container.CHECK_PORT} in this check) and serve Streamable HTTP "
                    "at /mcp.", code="server_unreachable", details=container.logs(cid)))


# --- output -----------------------------------------------------------------

def print_report(rep: Report, ctx: ci.CiContext, static_only: bool = False) -> None:
    print()
    for f in rep.findings:
        mark = "OK  " if f.ok and not f.warning else ("WARN" if f.ok else "FAIL")
        print(f"[{mark}] {f.check}: {f.message}")
        if f.docs and (not f.ok or f.warning):
            print(f"       How to fix: {f.docs}")
        if f.details and not f.ok:
            print("       Last lines of the log:")
            for line in f.details.splitlines():
                print("         " + line)
        if not f.ok:
            ci.annotate(ctx, "error", f"MCPBay: {f.check}",
                        f.message + (f" How to fix: {f.docs}" if f.docs else ""), f.file)
        elif f.warning:
            ci.annotate(ctx, "warning", f"MCPBay: {f.check}",
                        f.message + (f" See {f.docs}" if f.docs else ""), f.file)
    print()
    if static_only and rep.ready:
        print("MCPBay: the files are fine. The build and start were not checked (--static-only).")
    else:
        print("MCPBay: READY to host." if rep.ready else "MCPBay: NOT READY to host.")


def summary_markdown(rep: Report, badge_md: str | None) -> str:
    rows = ["## MCPBay check: " + ("ready ✅" if rep.ready else "not ready ❌"), "",
            "| Check | Result | |", "|---|---|---|"]
    for f in rep.findings:
        status = "✅" if f.ok and not f.warning else ("⚠️" if f.ok else "❌")
        link = f"[how to fix]({f.docs})" if f.docs and (not f.ok or f.warning) else ""
        rows.append(f"| {f.check} | {status} {f.message.replace('|', '/')} | {link} |")
    if badge_md:
        rows += ["", "Badge for your README:", "", "```markdown", badge_md, "```"]
    rows += ["", "Passing means the repository meets the hosting requirements, builds and "
             "starts. Security checks and moderation happen after you submit."]
    return "\n".join(rows)


def maybe_report(rep: Report, ctx: ci.CiContext, mode: str, full_run: bool) -> str | None:
    if mode == "never" or ctx.provider is None:
        return None
    if not full_run:
        print("MCPBay badge: not updated (the build and start were skipped).")
        return None
    if not ctx.reportable:
        print("MCPBay badge: updated only by runs on the default branch "
              f"({ctx.default_branch or 'unknown'}), not by this one.")
        return None
    try:
        token = ci.id_token(ctx)
        failed = rep.first_failure.code if rep.first_failure else None
        answer = report.send(token, rep.ready, failed, ctx.default_branch or "")
    except ci.TokenUnavailable as exc:
        print(f"MCPBay badge: not updated. {exc}")
        ci.annotate(ctx, "notice", "MCPBay badge", str(exc))
        return None
    except Exception as exc:  # noqa: BLE001 - the badge must never fail the check
        print(f"MCPBay badge: not updated ({exc}).")
        return None
    md = answer.get("markdown")
    if md:
        print("MCPBay badge for your README:")
        print("  " + md)
    return md


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mcpbay-check", description=__doc__.splitlines()[0])
    parser.add_argument("folder", nargs="?", default="",
                        help="server folder in a monorepo (default: the repository root)")
    parser.add_argument("--dockerfile", default=None, help="Dockerfile to build, if several")
    parser.add_argument("--static-only", action="store_true",
                        help="only check the files: no build, no start")
    parser.add_argument("--report", choices=["auto", "never"], default="auto",
                        help="update the MCPBay badge from CI runs on the default branch")
    parser.add_argument("--build-timeout", type=int, default=1200)
    parser.add_argument("--start-timeout", type=int, default=60)
    parser.add_argument("--json", dest="json_out", default=None, help="write the result here")
    parser.add_argument("--version", action="version", version=f"mcpbay-check {__version__}")
    args = parser.parse_args(argv)

    ctx = ci.detect()
    cwd = Path.cwd()
    root = _repo_root(cwd)
    folder = args.folder
    if not folder and cwd.resolve() != root.resolve():
        # Run from a server folder inside the repository: check that folder.
        try:
            folder = cwd.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            folder = ""
    rep = Report()
    print(f"mcpbay-check {__version__} — {root}")
    static_checks(root, folder, args.dockerfile, rep)

    full_run = False
    if rep.ready and not args.static_only:
        problem = container.docker_available()
        if problem:
            print(f"mcpbay-check cannot build the image: {problem}")
            print_report(rep, ctx)
            return 2
        runtime_checks(root, rep, ctx, args.build_timeout, args.start_timeout)
        full_run = True
    elif not rep.ready:
        print("The files have problems, so the build and start were skipped.")

    print_report(rep, ctx, static_only=args.static_only)
    badge_md = maybe_report(rep, ctx, args.report, full_run)
    ci.write_summary(summary_markdown(rep, badge_md))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps({
            "ready": rep.ready, "dockerfile": rep.dockerfile, "manifest": rep.manifest,
            "tools": rep.tools,
            "findings": [{"check": f.check, "ok": f.ok, "warning": f.warning, "code": f.code,
                          "message": f.message, "docs": f.docs} for f in rep.findings],
        }, indent=2), encoding="utf-8")
    return 0 if rep.ready else 1


if __name__ == "__main__":
    sys.exit(main())
