#!/usr/bin/env python3
# Copyright © 2026 Natzxdev (https://github.com/Natzxdev/OrityRust-Mod-Builds)
"""What the workflows write to the releases. Runs only trusted code: never in the job that compiles a mod.

    store.py register COMMIT            list COMMIT in store/builds.json
    store.py publish COMMIT SOURCE DIR  put the build job's result (DIR) in mods-COMMIT

Needs GH_TOKEN and GH_REPO.
"""
import concurrent.futures
import datetime
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

ABI = "arm64-v8a"
PROFILE = "fast"


def gh(*args, check=True):
    # The runs share one hourly allowance of API requests: one that finds it spent waits and asks again.
    for _ in range(8):
        done = subprocess.run(["gh", *args], capture_output=True, text=True)
        if not done.returncode or not re.search(r"rate limit|HTTP 429|too quickly", done.stderr, re.I):
            break
        # Asking for the allowance costs none of it. Some of it left means the short burst limit.
        reset = subprocess.run(["gh", "api", "rate_limit", "-q", ".resources.core|select(.remaining==0).reset"],
                               capture_output=True, text=True).stdout.strip()
        wait = max(int(reset) - time.time(), 0) + 5 if reset.isdigit() else 60
        print(f"store: GitHub's rate limit, waiting {int(wait)} s", flush=True)
        time.sleep(wait)
    if done.returncode and check:
        print(done.stderr.strip()[:300], file=sys.stderr, flush=True)
        done.check_returncode()
    return done


def answers(tag, folder, *suffixes):
    """Downloads the assets of `tag` ending so. Their public addresses cost no API requests."""
    release_id = gh("api", f"repos/{{owner}}/{{repo}}/releases/tags/{tag}", "-q", ".id").stdout.strip()
    urls = gh("api", "--paginate", f"repos/{{owner}}/{{repo}}/releases/{release_id}/assets?per_page=100",
              "-q", ".[].browser_download_url").stdout.split()

    def save(url):
        for wait in (2, 5, 0):
            try:
                with urllib.request.urlopen(url, timeout=60) as answer:
                    (folder / url.rsplit("/", 1)[1]).write_bytes(answer.read())
                return
            except OSError:
                # One gone meanwhile (replaced, or a failure that succeeded since) is left out.
                time.sleep(wait)

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(save, (u for u in urls if u.endswith(suffixes))))


def release(tag):
    if gh("release", "view", tag, check=False).returncode:
        # Two runs may make it at once: the second one's failure is fine if it is there now.
        gh("release", "create", tag, "--title", tag, "--notes", "OrityRust mod store", "--latest=false", check=False)
        gh("release", "view", tag)


def read(tag, name, folder):
    if gh("release", "download", tag, "-p", name, "-D", str(folder), "--clobber", check=False).returncode:
        return None
    return json.loads((folder / name).read_text())


def put(tag, folder, name, value=None):
    if value is not None:
        (folder / name).write_text(json.dumps(value))
    # Many runs write index.json at once: one that meets another's upload tries again.
    for wait in (2, 5, 10, 0):
        if not gh("release", "upload", tag, str(folder / name), "--clobber", check=not wait).returncode:
            return
        time.sleep(wait)


def register(commit):
    release("store")
    release("inbox")
    release(f"mods-{commit}")
    with tempfile.TemporaryDirectory() as tmp:
        folder = pathlib.Path(tmp)
        listed = read("store", "builds.json", folder) or {"schema": 1, "builds": []}
        rows = [b for b in listed["builds"] if b.get("build") != commit]
        rows.insert(0, {"build": commit, "date": datetime.date.today().isoformat(), "profile": PROFILE,
                        "abis": {ABI: {}}})
        put("store", folder, "builds.json", {"schema": 1, "builds": rows[:20]})


def publish(commit, source, built):
    job = f"{source[:32]}.{ABI}"
    tag = f"mods-{commit}"
    release(tag)
    with tempfile.TemporaryDirectory() as tmp:
        folder = pathlib.Path(tmp)
        try:
            record = json.loads((built / "native-mods.json").read_text())["libraries"][0]
            identity = record["identity"].split(" ")
            library = record["file"]
            if not re.fullmatch(r"lib[a-z0-9_]{1,64}\.so", library) or identity[0] != commit:
                raise ValueError("the build's record is not one to publish")
            data = (built / library).read_bytes()
            (folder / f"{job}.so").write_bytes(data)
            put(tag, folder, f"{job}.so")
            put(tag, folder, f"{job}.json", {
                "state": "done", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
                "id": identity[1], "version": identity[2], "source": source, "abi": ABI,
                "library": library, "identity": record["identity"]})
            gh("release", "delete-asset", tag, f"{job}.failed.json", "-y", check=False)
        except (OSError, ValueError, KeyError, IndexError) as problem:
            log = built / "build.log"
            text = log.read_text(errors="replace") if log.exists() else ""
            errors = [line[:160] for line in text.splitlines()
                      if line.startswith(("error", "mods:")) or "path or git dependency" in line][:4]
            # A compile error, or a mod this store can't build at all, is for good; a runner that ran out of
            # anything is not.
            settled = bool(re.search(r"error\[E\d+\]|needs the staged game|path or git dependency", text))
            put(tag, folder, f"{job}.failed.json", {
                "state": "failed", "settled": settled, "at": int(time.time()), "job": job,
                "error": (" ".join(errors) or f"The build failed: {problem}")[:600]})
        index(commit, folder)
    gh("release", "delete-asset", "inbox", f"{source}.hmod", "-y", check=False)


def index(commit, folder):
    """Made again from every answer in the release, so runs beside each other lose nothing for long."""
    tag = f"mods-{commit}"
    found = folder / "answers"
    found.mkdir(exist_ok=True)
    answers(tag, found, f".{ABI}.json", f".{ABI}.failed.json")
    mods, failed = [], []
    for path in sorted(found.iterdir()):
        row = json.loads(path.read_text())
        if row["state"] == "done":
            job = f"{row['source'][:32]}.{row['abi']}"
            mods.append({**row, "job": job, "file": f"{job}.so"})
        else:
            failed.append(row)
    put(tag, folder, "index.json", {"schema": 1, "build": commit, "mods": mods, "failed": failed})


if __name__ == "__main__":
    command, commit, *rest = sys.argv[1:]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        sys.exit("store: not a commit")
    if command == "register":
        register(commit)
    elif command == "publish" and len(rest) == 2 and re.fullmatch(r"[0-9a-f]{64}", rest[0]):
        publish(commit, rest[0], pathlib.Path(rest[1]))
    else:
        sys.exit(__doc__)
