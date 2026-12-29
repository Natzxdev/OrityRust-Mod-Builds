#!/usr/bin/env python3
# Copyright © 2026 Natzxdev (https://github.com/Natzxdev/OrityRust-Mod-Builds)
"""Sets the mod store up on Cloudflare from a phone: D1, the Worker, its bindings and secret.

    python scripts/pasang_cloudflare.py

Asks for the two tokens. Safe to run again: the database is kept, the Worker is replaced.
"""
import getpass
import json
import pathlib
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

REPO = "Natzxdev/OrityRust-Mod-Builds"
WORKER = "orityrust-build"
DATABASE = "orityrust-store"
CF = "https://api.cloudflare.com/client/v4"
SOURCE = pathlib.Path(__file__).resolve().parent.parent / "worker" / "src" / "index.js"
LAUNCHER = pathlib.Path.home() / "OrityRust-Launcher"
ADDRESS_FILE = "OrityRust/packaging/android/build-server.txt"


class Failed(Exception):
    pass


def call(url, token, method="GET", body=None, content_type="application/json"):
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "orityrust-setup", "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:400]
        raise Failed(f"{method} {urllib.parse.urlsplit(url).path} -> HTTP {error.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError) as error:
        raise Failed(f"Tidak bisa terhubung: {error}") from None


def ask_token(label):
    value = getpass.getpass(f"Tempel {label} lalu Enter (tidak terlihat): ").strip()
    if not value or any(c.isspace() for c in value):
        raise Failed(f"{label} kosong atau ada spasi.")
    return value


def yes(question):
    return input(f"{question} [y/N] ").strip().lower() == "y"


def account(token):
    accounts = call(f"{CF}/accounts", token)["result"]
    if not accounts:
        raise Failed("Token Cloudflare tidak melihat akun mana pun (cek izin Account Settings: Read).")
    if len(accounts) == 1:
        return accounts[0]["id"]
    for number, item in enumerate(accounts, 1):
        print(f"  {number}. {item['name']}")
    choice = input("Pilih nomor akun: ").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(accounts):
        raise Failed("Nomor akun salah.")
    return accounts[int(choice) - 1]["id"]


def database(base, token):
    found = call(f"{base}/d1/database?name={DATABASE}", token)["result"]
    for item in found:
        if item["name"] == DATABASE:
            return item["uuid"]
    return call(f"{base}/d1/database", token, "POST", {"name": DATABASE})["result"]["uuid"]


def upload(base, token, database_id, github_token):
    scripts = call(f"{base}/workers/scripts", token)["result"]
    if any(s["id"] == WORKER for s in scripts) and not yes(f"Worker '{WORKER}' sudah ada. Timpa?"):
        raise Failed("Dibatalkan.")
    metadata = {
        "main_module": "index.js",
        "compatibility_date": "2026-01-01",
        "bindings": [
            {"type": "d1", "name": "DB", "id": database_id},
            {"type": "plain_text", "name": "REPO", "text": REPO},
            {"type": "secret_text", "name": "GITHUB_TOKEN", "text": github_token},
        ],
    }
    boundary = uuid.uuid4().hex
    parts = [
        ('form-data; name="metadata"', "application/json", json.dumps(metadata).encode()),
        ('form-data; name="index.js"; filename="index.js"', "application/javascript+module", SOURCE.read_bytes()),
    ]
    body = b"".join(
        f"--{boundary}\r\nContent-Disposition: {disposition}\r\nContent-Type: {kind}\r\n\r\n".encode() + data + b"\r\n"
        for disposition, kind, data in parts
    ) + f"--{boundary}--\r\n".encode()
    call(f"{base}/workers/scripts/{WORKER}", token, "PUT", body, f"multipart/form-data; boundary={boundary}")


def publish_address(base, token):
    try:
        name = (call(f"{base}/workers/subdomain", token)["result"] or {}).get("subdomain")
    except Failed as problem:
        if "HTTP 404" not in str(problem):
            raise
        name = None
    if not name:
        name = input("Akun belum punya subdomain workers.dev. Ketik nama yang mau dipakai: ").strip().lower()
        call(f"{base}/workers/subdomain", token, "PUT", {"subdomain": name})
    call(f"{base}/workers/scripts/{WORKER}/subdomain", token, "POST", {"enabled": True})
    return f"https://{WORKER}.{name}.workers.dev"


def git(*args):
    return subprocess.run(["git", "-C", str(LAUNCHER), *args], check=True)


def point_launcher(address):
    target = LAUNCHER / ADDRESS_FILE
    if not target.is_file():
        print(f"Repo launcher tidak ada di {LAUNCHER}. Isi {ADDRESS_FILE} dengan alamat di atas.")
        return
    if not yes(f"Tulis alamat ini ke {ADDRESS_FILE}, commit, lalu push?"):
        return
    try:
        git("pull", "--ff-only")
        target.write_text(address + "\n")
        if subprocess.run(["git", "-C", str(LAUNCHER), "diff", "--quiet", "--", ADDRESS_FILE]).returncode:
            git("commit", "-m", "Point the build server at the OrityRust mod store", "--", ADDRESS_FILE)
        git("push")
    except (subprocess.CalledProcessError, OSError) as error:
        print(f"Git gagal ({error}). Worker tetap sudah terpasang; push manual.")


def main():
    if not SOURCE.is_file():
        raise Failed(f"Tidak ada {SOURCE}")
    cloudflare = ask_token("token Cloudflare")
    github_token = ask_token("token GitHub (fine-grained, repo mod builds)")
    repo = call(f"https://api.github.com/repos/{REPO}", github_token)
    if repo.get("private"):
        raise Failed(f"Repo {REPO} harus publik.")
    base = f"{CF}/accounts/{account(cloudflare)}"
    print("Database D1...")
    database_id = database(base, cloudflare)
    print("Upload Worker...")
    upload(base, cloudflare, database_id, github_token)
    address = publish_address(base, cloudflare)
    print(f"\nWorker terpasang: {address}")
    point_launcher(address)


if __name__ == "__main__":
    try:
        main()
    except Failed as problem:
        sys.exit(f"GAGAL: {problem}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nDibatalkan.")
