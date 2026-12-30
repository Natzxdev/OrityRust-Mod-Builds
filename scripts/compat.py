#!/usr/bin/env python3
# Copyright © 2026 Natzxdev (https://github.com/Natzxdev/OrityRust-Mod-Builds)
"""Which version of each catalog mod compiles against a build of OrityRust.

    compat.py probe ID OUT   (in the prepared OrityRust checkout) newest to oldest, until one compiles
    compat.py report DIR     merge every probe's answer into compat.json
"""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tomllib
import urllib.request
import zipfile

INDEX = "https://horizon-rust.github.io/horizon-mods/index.json"
MOST = 15


def fetch(url):
    if not url.startswith("https://"):
        raise ValueError("not an https address")
    request = urllib.request.Request(url, headers={"User-Agent": "orityrust-mod-builds"})
    with urllib.request.urlopen(request, timeout=60) as answer:
        return answer.read()


def probe(mod_id, out):
    projects = {p["id"]: p for p in json.loads(fetch(INDEX))["projects"]}
    project = projects.get(mod_id)
    result = {"id": mod_id, "works": None, "tried": []}
    out.mkdir(parents=True, exist_ok=True)
    versions = sorted(project["versions"], key=lambda v: v.get("published", ""), reverse=True) if project else []
    for version in versions[:MOST]:
        row = {"version": version["version"], "published": version.get("published"), "url": version["file"]["url"],
               "sha256": version["file"]["sha256"]}
        result["tried"].append(row)
        try:
            data = fetch(row["url"])
            if hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise ValueError("SHA-256 differs from the catalog")
            package = out.parent / f"{mod_id}.hmod"
            package.write_bytes(data)
            with zipfile.ZipFile(package) as z:
                native = tomllib.loads(z.read("horizon-mod.toml").decode()).get("native")
                if not isinstance(native, dict):
                    row["error"] = "not a native mod"
                    continue
                tables = sorted(k for k, v in native.items() if isinstance(v, (list, dict)))
                if tables:
                    row["error"] = "whole-game: " + ", ".join(tables)
                    row["native"] = {k: native[k] for k in tables}
                    row["files"] = z.namelist()[:200]
                    continue
        except Exception as problem:
            row["error"] = str(problem)[:300]
            continue
        run = subprocess.run(
            ["python3", "tools/android_native_sdk.py", "mods", str(out.parent / "libs"), str(package),
             "--profile", "fast", "--abi", "arm64-v8a"], capture_output=True, text=True)
        log = run.stdout + run.stderr
        if run.returncode == 0:
            result["works"] = row["version"]
            break
        lines = [x[:200] for x in log.splitlines() if re.match(r"(error|mods:)|\S+: ", x) and "warning" not in x]
        row["error"] = " ".join(lines[:5])[:800] or log[-800:]
        print(f"{mod_id} {row['version']}: {row['error']}", flush=True)
    (out / f"{mod_id}.json").write_text(json.dumps(result))
    print(f"{mod_id}: {result['works'] or 'no version compiles'}")


def report(folder):
    rows = [json.loads(p.read_text()) for p in sorted(folder.rglob("*.json"))]
    pathlib.Path("compat.json").write_text(json.dumps({"build": os.environ.get("BUILD"), "mods": rows}, indent=1))
    for row in rows:
        print(row["id"], row["works"] or "-")


if __name__ == "__main__":
    command, *rest = sys.argv[1:]
    if command == "probe" and re.fullmatch(r"[a-z0-9_-]{1,64}", rest[0]):
        probe(rest[0], pathlib.Path(rest[1]).resolve())
    elif command == "report":
        report(pathlib.Path(rest[0]))
    else:
        sys.exit(__doc__)
