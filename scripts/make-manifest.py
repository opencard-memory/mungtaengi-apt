#!/usr/bin/env python3
"""배포 페이로드(스테이징 디렉터리)의 manifest.json 을 만든다.

사용법: make-manifest.py <stage-dir>
환경변수(선택): GITHUB_SHA / GITHUB_REF / GITHUB_RUN_ID / GITHUB_RUN_NUMBER / GITHUB_EVENT_NAME
"""
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FINGERPRINT = os.environ.get("MUNGTAENGI_KEY_FPR", "18F1D7859B5F2D3276045394AC11CBFA485040E0")
REPOSITORY = "opencard-memory/mungtaengi-apt"


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit():
    p = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    if p.returncode == 0:
        return p.stdout.strip()
    return "0000000"


def deb_fields(path):
    out = subprocess.check_output(["dpkg-deb", "--field", str(path), "Package", "Version", "Architecture"], text=True)
    d = {}
    for line in out.splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            d[k.strip()] = v.strip()
    return d["Package"], d["Version"], d["Architecture"]


def main():
    if len(sys.argv) != 2:
        print("usage: make-manifest.py <stage-dir>", file=sys.stderr)
        return 2
    stage = Path(sys.argv[1])
    files = {}
    for sub in ("web", "keys", "server"):
        d = stage / sub
        for f in sorted(d.iterdir()):
            if f.is_file():
                rel = f"{sub}/{f.name}"
                files[rel] = {"sha256": sha256(f), "size": f.stat().st_size}
    packages = []
    deb_dir = stage / "debs"
    for f in sorted(deb_dir.iterdir()):
        if not f.is_file() or not f.name.endswith(".deb"):
            continue
        name, version, arch = deb_fields(f)
        packages.append({
            "name": name,
            "version": version,
            "architecture": arch,
            "filename": f.name,
            "sha256": sha256(f),
            "size": f.stat().st_size,
        })
    if not packages:
        print("debs/ 에 .deb 가 없습니다", file=sys.stderr)
        return 1
    manifest = {
        "schema": 1,
        "repository": REPOSITORY,
        "commit": os.environ.get("GITHUB_SHA") or git_commit(),
        "ref": os.environ.get("GITHUB_REF", "refs/heads/main"),
        "event": os.environ.get("GITHUB_EVENT_NAME", "local"),
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "run_number": os.environ.get("GITHUB_RUN_NUMBER", ""),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fingerprint": FINGERPRINT,
        "files": files,
        "packages": packages,
    }
    (stage / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(f"[manifest] files={len(files)} packages={len(packages)} commit={manifest['commit'][:10]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
