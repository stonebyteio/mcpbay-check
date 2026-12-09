import json
import os
from pathlib import Path

import pytest

from mcpbay_check import ci
from mcpbay_check.cli import static_checks
from mcpbay_check.dockerfile import DockerfileError, effective_command
from mcpbay_check.findings import Report
from mcpbay_check.manifest import ManifestError, paths_for, validate
from mcpbay_check.repo import ChoiceError, choose_dockerfile, escaping_symlinks, list_files

CASES = json.loads((Path(__file__).parent / "cases" / "manifest.json").read_text())["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_manifest_cases(case):
    if case["ok"]:
        validate(case["text"])
    else:
        with pytest.raises(ManifestError) as exc:
            validate(case["text"])
        assert case["error"] in str(exc.value)


def test_manifest_paths():
    assert paths_for("Dockerfile") == ["mcpbay.json"]
    assert paths_for("servers/a/Dockerfile") == ["servers/a/mcpbay.json", "mcpbay.json"]


@pytest.mark.parametrize("text,argv", [
    ('FROM x\nCMD ["node", "index.js"]\n', ["node", "index.js"]),
    ('FROM x\nENTRYPOINT ["python", "-m"]\nCMD ["srv"]\n', ["python", "-m", "srv"]),
    ('FROM x\n# CMD npm start\nCMD ["a", \\\n "b"]\n', ["a", "b"]),
    ('FROM a AS b\nCMD ["y"]\nFROM c\ncmd ["x"]\n', ["x"]),
])
def test_exec_form(text, argv):
    assert effective_command(text) == argv


@pytest.mark.parametrize("text,needle", [
    ("FROM x\nCMD npm start\n", "shell form"),
    ("FROM x\n", "no CMD or ENTRYPOINT"),
    ("FROM x\nCMD []\n", "empty"),
    ('FROM x\nCMD ["a", 1]\n', "array of strings"),
    # Same as the platform: every CMD in the file must use the exec form.
    ('FROM a AS b\nCMD npm start\nFROM c\nCMD ["x"]\n', "shell form"),
])
def test_exec_form_errors(text, needle):
    with pytest.raises(DockerfileError) as exc:
        effective_command(text)
    assert needle in str(exc.value)


def _tree(tmp_path, files):
    for rel in files:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('FROM x\nCMD ["a"]\n')
    return list_files(tmp_path)


def test_choose_root_dockerfile_wins(tmp_path):
    files = _tree(tmp_path, ["Dockerfile", "other/Dockerfile.prod"])
    assert choose_dockerfile(tmp_path, files) == "Dockerfile"


def test_choose_single_in_folder(tmp_path):
    files = _tree(tmp_path, ["srv/a/app.Dockerfile", "srv/b/Dockerfile"])
    assert choose_dockerfile(tmp_path, files, "srv/a") == "srv/a/app.Dockerfile"
    assert choose_dockerfile(tmp_path, files, "srv/b") == "srv/b/Dockerfile"


def test_choose_ambiguous(tmp_path):
    files = _tree(tmp_path, ["a/Dockerfile", "b/Dockerfile"])
    with pytest.raises(ChoiceError) as exc:
        choose_dockerfile(tmp_path, files)
    assert exc.value.code == "dockerfile_ambiguous"
    assert exc.value.candidates == ["a/Dockerfile", "b/Dockerfile"]


def test_excluded_folders_and_names(tmp_path):
    files = _tree(tmp_path, ["node_modules/x/Dockerfile", ".devcontainer/Dockerfile",
                             "Containerfile", "x.dockerignore"])
    assert choose_dockerfile(tmp_path, files) == "Containerfile"


def test_explicit_missing(tmp_path):
    files = _tree(tmp_path, ["Dockerfile"])
    with pytest.raises(ChoiceError) as exc:
        choose_dockerfile(tmp_path, files, explicit="nope/Dockerfile")
    assert exc.value.code == "dockerfile_not_found"


def test_not_found(tmp_path):
    (tmp_path / "README.md").write_text("x")
    with pytest.raises(ChoiceError) as exc:
        choose_dockerfile(tmp_path, list_files(tmp_path))
    assert exc.value.code == "dockerfile_not_found"


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_escaping_symlinks(tmp_path):
    (tmp_path / "inside.txt").write_text("x")
    os.symlink(tmp_path / "inside.txt", tmp_path / "ok-link")
    os.symlink("/etc/passwd", tmp_path / "bad-link")
    assert escaping_symlinks(tmp_path) == ["bad-link"]


def test_static_checks_report(tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM x\nCMD npm start\n")
    (tmp_path / "mcpbay.json").write_text('{"env": [{"name": "PORT"}]}')
    rep = Report()
    static_checks(tmp_path, "", None, rep)
    codes = [f.code for f in rep.findings if not f.ok]
    assert codes == ["dockerfile_invalid", "manifest_invalid"]
    assert rep.first_failure.docs.endswith("#build-fail-dockerfile_invalid")


def test_ci_detect_github(tmp_path):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"repository": {"default_branch": "main"}}))
    env = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_PATH": str(event),
           "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "push"}
    ctx = ci.detect(env)
    assert ctx.provider == "github" and ctx.reportable
    env["GITHUB_EVENT_NAME"] = "pull_request"
    env["GITHUB_REF"] = "refs/pull/3/merge"
    assert not ci.detect(env).reportable


def test_ci_detect_gitlab():
    env = {"GITLAB_CI": "true", "CI_COMMIT_BRANCH": "main", "CI_DEFAULT_BRANCH": "main",
           "CI_PIPELINE_SOURCE": "push"}
    assert ci.detect(env).reportable
    env["CI_PIPELINE_SOURCE"] = "merge_request_event"
    env.pop("CI_COMMIT_BRANCH")
    assert not ci.detect(env).reportable


def test_token_missing_messages():
    with pytest.raises(ci.TokenUnavailable) as exc:
        ci.id_token(ci.CiContext("github"), {})
    assert "id-token: write" in str(exc.value)
    with pytest.raises(ci.TokenUnavailable):
        ci.id_token(ci.CiContext("gitlab"), {})
