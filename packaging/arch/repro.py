#!/usr/bin/env python3
"""Record a successful makepkg run, then compare two JSON records. Python 3.11+."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def sha(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular file: {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_info(path):
    raw = subprocess.check_output(["bsdtar", "-xOf", str(path.resolve()), ".BUILDINFO"])
    fields = {}
    for line in raw.decode().splitlines():
        if line and not line.startswith("#"):
            key, sep, value = line.partition(" = ")
            if not sep:
                raise ValueError("invalid .BUILDINFO")
            fields.setdefault(key, []).append(value)
    required = ("format", "pkgname", "pkgver", "pkgarch", "pkgbuild_sha256sum",
                "packager", "builddate", "builddir", "buildtool", "buildtoolver")
    if any(len(fields.get(k, [])) != 1 for k in required) or not fields.get("installed"):
        raise ValueError("missing or duplicate .BUILDINFO fields")
    # Keep dependency details and personal packager strings out of public reports.
    env = {k: sorted(fields.get(k, [])) for k in
           ("installed", "packager", "builddir", "startdir", "buildtool", "buildtoolver", "buildenv")}
    return fields, digest(raw), digest(json.dumps(env, sort_keys=True).encode())


def snapshot(directory, recipe, sources, revision, epoch, makepkg_config=None):
    if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision) or epoch < 0:
        raise ValueError("invalid revision or epoch")
    config = Path("/etc/makepkg.conf")
    configs = [config, *sorted(config.with_name("makepkg.conf.d").glob("*.conf"))]
    recipe_sha = sha(recipe)
    record = {"format": 1, "revision": revision, "epoch": epoch,
              "config": {p.name: sha(p) for p in configs},
              "sources": {s.name: sha(s) for s in sources},
              "recipe": recipe_sha, "packages": {}}
    if makepkg_config is not None:
        record["config"]["build/makepkg.conf"] = sha(makepkg_config)
    if len(record["sources"]) != len(sources):
        raise ValueError("ambiguous source names")
    for path in sorted(directory.glob("*.pkg.tar*")):
        if path.name.endswith(".sig"):
            continue
        if not re.fullmatch(r"[A-Za-z0-9_@+.:~-]+\.pkg\.tar(?:\.(?:zst|gz|xz|bz2|lrz|lzo|lz4|Z|lz))?", path.name):
            raise ValueError(f"unexpected package filename: {path.name!r}")
        checksum = sha(path)
        fields, info, environment = read_info(path)
        if fields["pkgbuild_sha256sum"] != [recipe_sha] or fields["builddate"] != [str(epoch)]:
            raise ValueError(f"recipe or builddate does not match: {path.name}")
        record["packages"][path.name] = {"sha256": checksum, "buildinfo": info, "env": environment}
    if not record["packages"]:
        raise ValueError("no packages to compare")
    return record


def validate(record):
    if (not isinstance(record, dict) or record.get("format") != 1
            or not isinstance(record.get("revision"), str)
            or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", record["revision"])
            or type(record.get("epoch")) is not int or record["epoch"] < 0):
        raise ValueError("invalid manifest header")
    for key in ("packages", "config", "sources"):
        if not isinstance(record.get(key), dict) or (key != "sources" and not record[key]):
            raise ValueError(f"invalid {key} collection")
    hashes = [record.get("recipe"), *record["sources"].values(), *record["config"].values()]
    for pkg in record["packages"].values():
        if not isinstance(pkg, dict):
            raise ValueError("invalid package entry")
        hashes.extend(pkg.get(k) for k in ("sha256", "buildinfo", "env"))
    if any(not isinstance(h, str) or not re.fullmatch("[0-9a-f]{64}", h) for h in hashes):
        raise ValueError("invalid SHA-256 value")


def compare(a, b):
    validate(a)
    validate(b)
    first, second = a["packages"], b["packages"]
    common = sorted(first.keys() & second.keys())
    changed = [p for p in common if first[p]["sha256"] != second[p]["sha256"]]
    drift = [p for p in common if first[p]["env"] != second[p]["env"]]
    inputs = [k for k in ("revision", "epoch", "config") if a[k] != b[k]]
    detail = dict(missing=sorted(first.keys() - second.keys()),
                  extra=sorted(second.keys() - first.keys()), changed=changed,
                  metadata=[p for p in common if first[p]["buildinfo"] != second[p]["buildinfo"]],
                  environment_drift=drift, input_drift=inputs,
                  source_changed=a["sources"] != b["sources"], recipe_changed=a["recipe"] != b["recipe"])
    if drift or inputs or not common:
        status = "INCONCLUSIVE"
    elif detail["source_changed"] or detail["recipe_changed"]:
        status = "SOURCE_DIFFERENT"
    elif changed or detail["missing"] or detail["extra"] or detail["metadata"]:
        status = "DIFFERENT"
    else:
        status = "MATCH"
    return {"status": status, **detail}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="mode", required=True)
    save = subs.add_parser("snapshot")
    save.add_argument("directory", type=Path)
    save.add_argument("--recipe", type=Path, required=True)
    save.add_argument("--makepkg-config", type=Path, help="Additional config passed to makepkg --config")
    save.add_argument("--source", type=Path, action="append", default=[])
    save.add_argument("--revision", required=True)
    save.add_argument("--epoch", required=True, type=int)
    verify = subs.add_parser("compare")
    verify.add_argument("first", type=Path)
    verify.add_argument("second", type=Path)
    args = cli.parse_args()
    try:
        if args.mode == "snapshot":
            report = snapshot(args.directory, args.recipe, args.source, args.revision, args.epoch, args.makepkg_config)
            validate(report)
            print(json.dumps(report, sort_keys=True, separators=(",", ":")))
            return 0
        report = compare(json.loads(args.first.read_text()), json.loads(args.second.read_text()))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"INCONCLUSIVE: {error}", file=sys.stderr)
        if args.mode == "snapshot":
            return 2
        report = {"status": "INCONCLUSIVE", "reason": "invalid or missing manifest"}
    print(json.dumps(report, sort_keys=True, indent=2))
    return {"MATCH": 0, "DIFFERENT": 1, "SOURCE_DIFFERENT": 1, "INCONCLUSIVE": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
