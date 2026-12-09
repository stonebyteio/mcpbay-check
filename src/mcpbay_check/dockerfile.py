"""CMD / ENTRYPOINT must use the exec form (a JSON array).

`CMD ["node", "build/index.js"]` is accepted, `CMD npm start` is not:
https://mcpbay.pro/docs/build-errors.html#build-fail-dockerfile_invalid
"""
from __future__ import annotations

import json


class DockerfileError(Exception):
    pass


def logical_lines(text: str) -> list[str]:
    """Lines with backslash continuations joined and comment lines dropped."""
    lines: list[str] = []
    buf = ""
    for raw in text.splitlines():
        if buf == "" and raw.lstrip().startswith("#"):
            continue
        if raw.rstrip().endswith("\\"):
            buf += raw.rstrip()[:-1] + " "
            continue
        buf += raw
        lines.append(buf)
        buf = ""
    if buf:
        lines.append(buf)
    return lines


def _exec_array(rest: str, instruction: str) -> list[str]:
    rest = rest.strip()
    if not rest.startswith("["):
        raise DockerfileError(
            f"{instruction} uses the shell form ({instruction} {rest}). Use the exec "
            f'form, a JSON array: {instruction} ["executable", "arg"].')
    try:
        arr = json.loads(rest)
    except ValueError as exc:
        raise DockerfileError(f"{instruction} is not a valid JSON array: {rest}") from exc
    if not isinstance(arr, list) or not all(isinstance(x, str) for x in arr):
        raise DockerfileError(f"{instruction} must be a JSON array of strings: {rest}")
    return arr


def effective_command(text: str) -> list[str]:
    """The command the image runs: last ENTRYPOINT array + last CMD array."""
    entrypoint: list[str] | None = None
    cmd: list[str] | None = None
    for line in logical_lines(text):
        parts = line.strip().split(None, 1)
        if not parts:
            continue
        keyword = parts[0].upper()
        rest = parts[1] if len(parts) > 1 else ""
        if keyword == "ENTRYPOINT":
            entrypoint = _exec_array(rest, "ENTRYPOINT")
        elif keyword == "CMD":
            cmd = _exec_array(rest, "CMD")
    if entrypoint is None and cmd is None:
        raise DockerfileError("The Dockerfile has no CMD or ENTRYPOINT. Add an exec-form "
                              'CMD, for example CMD ["node", "build/index.js"].')
    combined = (entrypoint or []) + (cmd or [])
    if not combined:
        raise DockerfileError("CMD and ENTRYPOINT are empty. Declare the command that "
                              "starts the server.")
    return combined
