"""Which Dockerfile MCPBay builds, and whether the repository is safe to build.

The rules are the ones published in
https://mcpbay.pro/docs/server-requirements.html#dockerfile:

  1. an explicitly chosen Dockerfile;
  2. the folder (repository root by default) has a file named Dockerfile;
  3. exactly one Dockerfile inside that folder;
  4. otherwise you have to choose one.

A Dockerfile is a file named Dockerfile, Dockerfile.<suffix>, <name>.Dockerfile
or Containerfile. node_modules, vendor, .git and .devcontainer are not searched.
"""
from __future__ import annotations

import os
import posixpath
from pathlib import Path

DEFAULT_DOCKERFILE = "Dockerfile"
EXCLUDED_DIRS = frozenset({"node_modules", "vendor", ".git", ".devcontainer"})
MAX_PATH = 200


class ChoiceError(Exception):
    def __init__(self, code: str, message: str, candidates: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.candidates = candidates or []


def is_dockerfile_name(name: str) -> bool:
    if name.endswith(".dockerignore"):
        return False
    return (name in (DEFAULT_DOCKERFILE, "Containerfile")
            or name.startswith(DEFAULT_DOCKERFILE + ".")
            or name.endswith("." + DEFAULT_DOCKERFILE))


def list_files(root: Path) -> list[str]:
    """Repo-relative POSIX paths of every file, the excluded folders skipped."""
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        rel = Path(dirpath).relative_to(root).as_posix()
        for name in filenames:
            out.append(name if rel == "." else f"{rel}/{name}")
    return sorted(out)


def find_dockerfiles(files: list[str]) -> list[str]:
    return sorted(p for p in files
                  if is_dockerfile_name(posixpath.basename(p)) and len(p) <= MAX_PATH)


def _under(path: str, folder: str) -> bool:
    return not folder or path.startswith(folder + "/")


def choose_dockerfile(root: Path, files: list[str], folder: str = "",
                      explicit: str | None = None) -> str:
    folder = folder.strip().strip("/")
    if folder == ".":
        folder = ""
    candidates = find_dockerfiles(files)
    if explicit:
        wanted = explicit.strip().lstrip("./").strip("/")
        if (root / wanted).is_file():
            return wanted
        raise ChoiceError("dockerfile_not_found",
                          f"The chosen Dockerfile {wanted!r} is not in the repository.",
                          candidates)
    if not candidates:
        raise ChoiceError("dockerfile_not_found", "No Dockerfile found in the repository.")
    exact = posixpath.join(folder, DEFAULT_DOCKERFILE) if folder else DEFAULT_DOCKERFILE
    if exact in candidates:
        return exact
    scope = folder if folder and (root / folder).is_dir() else ""
    inside = [c for c in candidates if _under(c, scope)]
    if len(inside) == 1:
        return inside[0]
    raise ChoiceError(
        "dockerfile_ambiguous",
        "Several Dockerfiles found. Choose one with the `dockerfile` input "
        "(or point `path` at the server folder).",
        inside or candidates)


def escaping_symlinks(root: Path) -> list[str]:
    """Symlinks anywhere in the repository whose target is outside it."""
    real_root = root.resolve()
    bad: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in [*dirnames, *filenames]:
            p = Path(dirpath) / name
            if not p.is_symlink():
                continue
            target = p.resolve()
            if not (target == real_root or target.is_relative_to(real_root)):
                bad.append(p.relative_to(root).as_posix())
    return sorted(bad)
