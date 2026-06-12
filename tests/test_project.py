import json

from autopilot_core import project_tools


def make_reader(files):
    """files: {basename: contents} -> a read(path)->str|None over a fake cwd."""
    def read(path):
        import os
        return files.get(os.path.basename(path))
    return read


def test_package_json_scripts():
    files = {"package.json": json.dumps({"scripts": {"test": "vitest", "build": "tsc"}})}
    pats = project_tools("/proj", read=make_reader(files))
    assert "Bash(pnpm run test)" in pats
    assert "Bash(npm run build)" in pats


def test_package_json_scripts_skip_deploy():
    # a 'deploy' npm script must NOT be auto-allowed (parity with Makefile target skip)
    files = {"package.json": json.dumps({"scripts": {"deploy": "...", "test": "vitest"}})}
    pats = project_tools("/proj", read=make_reader(files))
    assert "Bash(pnpm run test)" in pats
    assert not any("deploy" in p for p in pats)


def test_cargo_present():
    pats = project_tools("/proj", read=make_reader({"Cargo.toml": "[package]"}))
    assert "Bash(cargo test)" in pats


def test_makefile_targets_skip_deploy():
    mk = "build:\n\techo\ndeploy:\n\techo\ntest:\n\techo\n"
    pats = project_tools("/proj", read=make_reader({"Makefile": mk}))
    assert "Bash(make build)" in pats
    assert "Bash(make test)" in pats
    assert "Bash(make deploy)" not in pats


def test_empty_project():
    assert project_tools("/proj", read=make_reader({})) == []
