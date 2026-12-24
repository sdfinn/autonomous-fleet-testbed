# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Rebuilding a brain release package under a new name (tools/brain_package.py), on a
small stand-in package: no network file, no server."""
import json
import pathlib

import pytest

from tools import brain_package

REPO = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def source(tmp_path):
    package = tmp_path / "brain-old"
    (package / "model").mkdir(parents=True)
    (package / "selftest").mkdir()
    (package / "config.json").write_text(json.dumps({"name": "brain-old", "model_file": "model/net.gguf"}))
    (package / "model" / "net.gguf").write_bytes(b"not a real network" * 100)
    (package / "system_prompt_v2.txt").write_text("You are the inspector.")
    (package / "selftest" / "recorded_standard.jsonl").write_text('{"id": "s1", "order": {"order": "continue"}}\n')
    (package / "brain_loop.py").write_text("# the loop the old package carried\n")
    (package / "selftest.py").write_text("# the self-test the old package carried\n")
    brain_package.write_manifest(package, {"recipe": "e-open", "seed": 2})
    (package / "llama-server.log").write_text("left behind by a run")
    (package / "selftest_result.json").write_text("{}")
    return package


def test_rebuild_renames_swaps_in_this_repos_loop_and_keeps_the_rest_byte_for_byte(source, tmp_path):
    out = tmp_path / "brain-new"
    manifest = brain_package.rebuild(source, out, "brain-new")

    assert manifest["name"] == "brain-new"
    assert json.loads((out / "config.json").read_text())["name"] == "brain-new"
    assert json.loads((out / "config.json").read_text())["model_file"] == "model/net.gguf"
    for file in brain_package.LOOP_FILES:
        assert (out / file).read_bytes() == (REPO / "brain" / file).read_bytes()
    for same in ("model/net.gguf", "system_prompt_v2.txt", "selftest/recorded_standard.jsonl"):
        assert (out / same).read_bytes() == (source / same).read_bytes()
    assert brain_package.wrong_files(out) == []


def test_rebuild_records_where_the_package_came_from(source, tmp_path):
    manifest = brain_package.rebuild(source, tmp_path / "brain-new", "brain-new")
    about = manifest["about"]
    assert about["recipe"] == "e-open" and about["seed"] == 2
    assert about["rebuilt_from"]["name"] == "brain-old"
    assert about["rebuilt_from"]["manifest_sha256"] == brain_package.sha256(source / "MANIFEST.json")


def test_what_a_run_leaves_behind_is_not_carried_over(source, tmp_path):
    out = tmp_path / "brain-new"
    manifest = brain_package.rebuild(source, out, "brain-new")
    assert not (out / "llama-server.log").exists() and not (out / "selftest_result.json").exists()
    assert "MANIFEST.json" not in manifest["files"]


def test_a_source_that_does_not_match_its_manifest_is_refused(source, tmp_path):
    (source / "system_prompt_v2.txt").write_text("You are the inspector. Be bold.")
    with pytest.raises(brain_package.PackageError, match="system_prompt_v2.txt"):
        brain_package.rebuild(source, tmp_path / "brain-new", "brain-new")
    assert not (tmp_path / "brain-new").exists()


def test_an_existing_folder_is_never_overwritten(source, tmp_path):
    out = tmp_path / "brain-new"
    out.mkdir()
    (out / "keep.txt").write_text("mine")
    with pytest.raises(brain_package.PackageError, match="already exists"):
        brain_package.rebuild(source, out, "brain-new")
    assert (out / "keep.txt").read_text() == "mine"


def test_a_folder_that_is_not_a_package_is_refused(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(brain_package.PackageError, match="not a brain release package"):
        brain_package.rebuild(tmp_path / "empty", tmp_path / "out", "x")


def test_check_names_a_changed_and_a_missing_file(source, capsys):
    assert brain_package.main(["check", str(source)]) == 0
    (source / "system_prompt_v2.txt").write_text("edited on the robot")
    (source / "model" / "net.gguf").unlink()
    assert brain_package.main(["check", str(source)]) == 1
    said = capsys.readouterr().out
    assert "system_prompt_v2.txt" in said and "model/net.gguf" in said


def test_the_command_line_reports_a_refusal_without_a_traceback(source, tmp_path, capsys):
    (tmp_path / "there").mkdir()
    assert brain_package.main(["rebuild", str(source), str(tmp_path / "there"), "--name", "x"]) == 2
    assert "already exists" in capsys.readouterr().err
