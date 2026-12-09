"""Build the image and run it the way a hosted server runs: PORT set, no keys,
512 MB of memory, one CPU.

Everything goes through the docker CLI, so the check works wherever `docker`
works: a GitHub-hosted runner, GitLab with a docker:dind service, a laptop.
"""
from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlparse

# The port the check asks the server to listen on. Deliberately not 3000 or
# 8080: a server that ignores PORT and listens on a fixed port fails here,
# exactly as it would after submission.
CHECK_PORT = 7317
MEMORY = "512m"
CPUS = "1"


class DockerError(Exception):
    pass


@dataclass
class BuildResult:
    ok: bool
    image: str
    log_tail: str
    seconds: float


def docker_available() -> str | None:
    """None when docker works, otherwise a message saying why not."""
    if not shutil.which("docker"):
        return "docker is not installed or not on PATH"
    try:
        out = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"docker does not answer: {exc}"
    if out.returncode != 0:
        return "the docker daemon is not reachable: " + (out.stderr.strip() or out.stdout.strip())
    return None


def published_host() -> str:
    """Where ports published by `docker run -p` can be reached from here."""
    docker_host = os.environ.get("DOCKER_HOST", "")
    if docker_host.startswith("tcp://"):
        return urlparse(docker_host).hostname or "127.0.0.1"
    return "127.0.0.1"


def _tail(text: str, lines: int = 40) -> str:
    return "\n".join(text.rstrip().splitlines()[-lines:])


def build(context_dir: str, dockerfile: str, timeout: int, echo) -> BuildResult:
    image = f"mcpbay-check-{secrets.token_hex(4)}"
    cmd = ["docker", "build", "--pull", "-f", dockerfile, "-t", image, context_dir]
    started = time.monotonic()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace")
    collected: list[str] = []
    timer = threading.Timer(timeout, proc.kill)
    timer.start()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            collected.append(line)
            echo(line.rstrip("\n"))
        proc.wait(timeout=30)
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
    seconds = time.monotonic() - started
    if seconds >= timeout:
        collected.append(f"\nThe build ran longer than {timeout} s and was stopped.\n")
    return BuildResult(proc.returncode == 0, image, _tail("".join(collected)), seconds)


def run(image: str, env: dict[str, str]) -> str:
    """Start the container detached; returns its id."""
    cmd = ["docker", "run", "-d", "--memory", MEMORY, "--cpus", CPUS,
           "-p", str(CHECK_PORT), "-e", f"PORT={CHECK_PORT}"]
    for name in env:
        cmd += ["-e", name]          # value comes from our environment, never argv
    cmd.append(image)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120,
                         env={**os.environ, **env})
    if out.returncode != 0:
        raise DockerError(out.stderr.strip() or out.stdout.strip())
    return out.stdout.strip()


def mapped_port(container: str) -> int:
    out = subprocess.run(["docker", "port", container, f"{CHECK_PORT}/tcp"],
                         capture_output=True, text=True, timeout=30)
    for line in out.stdout.splitlines():
        port = line.rsplit(":", 1)[-1].strip()
        if port.isdigit():
            return int(port)
    raise DockerError("could not read the published port of the container")


def state(container: str) -> tuple[bool, int | None, bool]:
    """(running, exit code when stopped, killed for running out of memory)."""
    out = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}} {{.State.ExitCode}} {{.State.OOMKilled}}",
         container], capture_output=True, text=True, timeout=30)
    parts = out.stdout.split()
    if len(parts) != 3:
        return False, None, False
    running = parts[0] == "true"
    return running, None if running else int(parts[1]), parts[2] == "true"


def logs(container: str, lines: int = 40) -> str:
    out = subprocess.run(["docker", "logs", "--tail", str(lines), container],
                         capture_output=True, text=True, errors="replace", timeout=30)
    return (out.stdout + out.stderr).rstrip()


def cleanup(container: str | None, image: str | None) -> None:
    if container:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=60)
    if image:
        subprocess.run(["docker", "rmi", "-f", image], capture_output=True, timeout=120)
