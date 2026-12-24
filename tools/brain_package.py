# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Rebuild a brain release package under a new name, with this repo's brain loop.

A brain release package is one folder that pins everything deciding the brain's
answers: the network file, the system prompt, the contract (config.json), the rule
book, the brain loop, the self-test, its test events and the answers recorded when the
package was made (docs/brain-handover.md, "A brain is a package, not a file"). The
package's name is written inside config.json and every file is under a checksum in
MANIFEST.json, so a package is never renamed by renaming its folder.

    python -m tools.brain_package rebuild <source package> <new folder> --name brain-r2.0

copies the source package, puts this repo's brain/brain_loop.py and brain/selftest.py
in place of the copies it carried, writes the new name, and writes a new manifest. The
recorded answers are copied unchanged: the new package's own self-test (run it next)
is what proves the rebuilt package still gives them.

    python -m tools.brain_package check <package>

checks every file of a package against its manifest and prints what is wrong.

Nothing here needs the network file to be a real one, and nothing starts a server.
"""
import argparse
import hashlib
import json
import pathlib
import shutil
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
LOOP_FILES = ("brain_loop.py", "selftest.py")
# Written by a run, never part of what a package is.
NOT_PACKAGED = {"MANIFEST.json", "selftest_result.json", "llama-server.log"}


class PackageError(Exception):
    """The source package is not something this tool can safely rebuild."""


def sha256(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def wrong_files(package) -> list:
    """Names of the manifest's files that are missing or do not match their checksum."""
    package = pathlib.Path(package)
    manifest = json.loads((package / "MANIFEST.json").read_text())
    return [name for name, want in manifest["files"].items()
            if not (package / name).is_file() or sha256(package / name) != want["sha256"]]


def write_manifest(package, about: dict) -> dict:
    """Checksums of every file in the package. Written last."""
    package = pathlib.Path(package)
    files = {str(p.relative_to(package)): {"sha256": sha256(p), "bytes": p.stat().st_size}
             for p in sorted(package.rglob("*"))
             if p.is_file() and p.name not in NOT_PACKAGED and "__pycache__" not in p.parts}
    config = json.loads((package / "config.json").read_text())
    manifest = {"name": config["name"], "made": time.strftime("%Y-%m-%d %H:%M"),
                "about": about, "files": files}
    (package / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def rebuild(source, out, name: str, loop_dir=REPO / "brain") -> dict:
    """Copy `source` to `out` as package `name`, with the brain loop from `loop_dir`.

    Refuses a source whose files do not match its own manifest (a rebuilt package
    would then carry the damage under a fresh checksum), and refuses to overwrite.
    """
    source, out, loop_dir = pathlib.Path(source), pathlib.Path(out), pathlib.Path(loop_dir)
    if not (source / "MANIFEST.json").is_file() or not (source / "config.json").is_file():
        raise PackageError(f"{source} is not a brain release package (no MANIFEST.json or config.json)")
    bad = wrong_files(source)
    if bad:
        raise PackageError(f"{source} does not match its own manifest: {', '.join(bad)}")
    if out.exists():
        raise PackageError(f"{out} already exists; remove it yourself if it is meant to be replaced")
    for file in LOOP_FILES:
        if not (loop_dir / file).is_file():
            raise PackageError(f"{loop_dir / file} is missing")

    was = json.loads((source / "MANIFEST.json").read_text())
    out.mkdir(parents=True)
    for relative in was["files"]:
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, target)
    for file in LOOP_FILES:
        shutil.copy2(loop_dir / file, out / file)

    config = json.loads((out / "config.json").read_text())
    config["name"] = name
    (out / "config.json").write_text(json.dumps(config, indent=1))

    about = dict(was.get("about", {}))
    about["rebuilt_from"] = {"name": was["name"], "made": was.get("made"),
                             "manifest_sha256": sha256(source / "MANIFEST.json")}
    about["made_by"] = "tools/brain_package.py rebuild"
    return write_manifest(out, about)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("rebuild", help="copy a package under a new name with this repo's brain loop")
    one.add_argument("source")
    one.add_argument("out")
    one.add_argument("--name", required=True)
    two = commands.add_parser("check", help="check a package's files against its manifest")
    two.add_argument("package")
    args = parser.parse_args(argv)
    try:
        if args.command == "rebuild":
            manifest = rebuild(args.source, args.out, args.name)
            print(f"{manifest['name']}: {len(manifest['files'])} files written to {args.out}; "
                  f"now run its selftest.py to prove the recorded answers still hold")
            return 0
        bad = wrong_files(args.package)
        print(f"{args.package}: {len(bad)} file(s) wrong", *bad)
        return 1 if bad else 0
    except (PackageError, OSError, ValueError, KeyError) as error:
        print(f"brain_package: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
