#!/usr/bin/env python3
# Copyright © 2026 Natzxdev (https://github.com/Natzxdev/OrityRust-Mod-Builds)
"""Compiles the catalog's native mods for a build before any player asks: for each mod without an answer
yet, the version the app installs goes to the inbox and build.yml is started for it, as the Worker does.
Only reads the packages' manifests: nothing of a mod runs here.

    prebuild.py COMMIT [--dry-run]

Needs GH_TOKEN and GH_REPO.
"""
import hashlib
import io
import json
import pathlib
import re
import sys
import tempfile
import time
import tomllib
import urllib.request
import zipfile

from store import ABI, answers, gh

INDEX = "https://horizon-rust.github.io/horizon-mods/index.json"
GAME = "26.3"
# The same as the app's PINNED (ha_launcher/browser/horizon.rs): newer versions don't compile.
PINNED = {"bridgingmod": "0.2.4", "dynamictrees": "0.1.17"}
# The Worker takes no larger mod, so the app never asks for one.
LARGEST = 10 * 1024 * 1024


def fetch(url):
    if not url.startswith("https://"):
        raise ValueError("not an https address")
    request = urllib.request.Request(url, headers={"User-Agent": "orityrust-mod-builds"})
    with urllib.request.urlopen(request, timeout=60) as answer:
        data = answer.read(LARGEST + 1) if url.endswith(".hmod") else answer.read()
    if url.endswith(".hmod") and len(data) > LARGEST:
        raise ValueError("too large")
    return data


def wanted(index):
    """(id, version) the app would install for each native mod."""
    revoked = {(r.get("id"), r.get("sha256")) for r in index.get("revoked", [])}
    for project in index["projects"]:
        if project.get("kind") != "native-mod" or not re.fullmatch(r"[a-z0-9_-]{1,64}", project["id"]):
            continue
        for version in project.get("versions", []):
            pin = PINNED.get(project["id"])
            if version.get("game") != GAME or (pin and version["version"] != pin):
                continue
            if (project["id"], version["file"]["sha256"]) in revoked:
                continue
            yield project["id"], version
            break


def answered(tag):
    """The jobs of `tag` that need no run: built, or failed for good."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = pathlib.Path(tmp)
        answers(tag, folder, f".{ABI}.json", f".{ABI}.failed.json")
        done = set()
        for path in folder.iterdir():
            if path.name.endswith(".failed.json"):
                if json.loads(path.read_text()).get("settled"):
                    done.add(path.name.removesuffix(".failed.json"))
            else:
                done.add(path.name.removesuffix(".json"))
    return done


def main(commit, dry):
    done = answered(f"mods-{commit}")
    counts = {"started": 0, "there": 0, "needs the whole game": 0, "not readable": 0}
    for mod_id, version in wanted(json.loads(fetch(INDEX))):
        source = version["file"]["sha256"]
        if not re.fullmatch(r"[0-9a-f]{64}", source):
            counts["not readable"] += 1
            continue
        if f"{source[:32]}.{ABI}" in done:
            counts["there"] += 1
            continue
        try:
            data = fetch(version["file"]["url"])
            if hashlib.sha256(data).hexdigest() != source:
                raise ValueError("SHA-256 differs from the catalog")
            with zipfile.ZipFile(io.BytesIO(data)) as package:
                native = tomllib.loads(package.read("horizon-mod.toml").decode())["native"]
            if any(isinstance(value, (list, dict)) for value in native.values()):
                counts["needs the whole game"] += 1
                continue
            if not dry:
                with tempfile.TemporaryDirectory() as tmp:
                    path = pathlib.Path(tmp) / f"{source}.hmod"
                    path.write_bytes(data)
                    gh("release", "upload", "inbox", str(path), "--clobber")
                gh("workflow", "run", "build.yml", "--ref", "main", "-f", f"build={commit}", "-f", f"source={source}")
                # Spread out: each run spends API requests of the hourly allowance players' compiles need too.
                time.sleep(20)
            counts["started"] += 1
            print(f"{mod_id} {version['version']}", flush=True)
        except Exception as problem:
            counts["not readable"] += 1
            print(f"{mod_id}: {str(problem)[:200]}", flush=True)
    print(", ".join(f"{name}: {count}" for name, count in counts.items()))


if __name__ == "__main__":
    if len(sys.argv) < 2 or not re.fullmatch(r"[0-9a-f]{40}", sys.argv[1]):
        sys.exit(__doc__)
    main(sys.argv[1], "--dry-run" in sys.argv[2:])
