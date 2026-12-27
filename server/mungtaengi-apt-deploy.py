#!/usr/bin/python3
"""mungtaengi-apt-deploy — apt.opencard.uk (dc01) 배포 수신기.

opencard-memory/mungtaengi-apt 의 GitHub Actions(.github/workflows/deploy-apt.yml)가
만든 배포 페이로드(tar.gz)를 dc01 에 반영한다. SSH 전용 배포 키는 authorized_keys 의
forced command(`sudo -n /usr/local/sbin/mungtaengi-apt-deploy <spool>` )로만 이 스크립트를
실행할 수 있다.

페이로드 구성 (scripts/make-payload.sh 가 생성):
  manifest.json
  web/<index.html,style.css,app.js,favicon.svg,robots.txt,sitemap.xml,install.sh,mungtaengi.sources>
  keys/mungtaengi-archive-keyring.{gpg,asc}
  server/publish.sh
  server/nginx-apt.opencard.uk.conf
  debs/<패키지>_<버전>_<아키텍처>.deb

동작:
  1. 페이로드 구조·경로·해시·GPG 지문·dpkg 메타데이터 검증 (경로 탈출·심볼릭 링크 거부)
  2. /srv/mungtaengi-apt 웹 파일·공개키 동기화 (바뀐 파일만, 이전 파일은 백업)
  3. /opt/mungtaengi-apt/publish.sh 동기화 (바뀐 경우만)
  4. pool 병합: 기존 어드민(/api/admin/apt) 게시분을 지우지 않고 유지.
     - 같은 파일·같은 해시        → unchanged
     - 같은 이름·내용 동일(재빌드) → kept_equivalent (기존 파일 유지)
     - 같은 버전·내용 다름        → replaced (백업 후 교체, 버전 올리기 권장 경고)
     - 새 파일                    → added
  5. 새/교체 패키지가 있을 때만: 임시 저장소에서 publish.sh 로 인덱스·서명 생성 → 검증 →
     pool 반영 + dists 원자적 교체 (어드민 퍼블리시와 같은 /run/lock/mungtaengi-admin-publish.lock 사용)
  6. nginx 설정이 바뀌었으면 nginx -t 통과 시에만 반영·reload (실패 시 롤백)
  7. /srv/mungtaengi-apt/deploy-info.json 갱신 (커밋·실행 ID·시각)
  8. stdout 마지막 줄에 `MUNGTAENGI_DEPLOY_RESULT {json}` 출력

안전 원칙: pool 의 기존 .deb 는 절대 삭제하지 않는다. GPG 비밀키(/opt/mungtaengi-apt/gnupg)는
읽기만 하고 페이로드로 받지 않는다. 공개키는 고정 지문과 일치할 때만 반영한다.
"""
import ctypes
import errno
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path("/srv/mungtaengi-apt")
OPT = Path("/opt/mungtaengi-apt")
PUBLISH = OPT / "publish.sh"
GNUPGHOME = OPT / "gnupg"
NGINX_SITE = Path("/etc/nginx/sites-available/apt.opencard.uk")
LOCK_PATH = Path("/run/lock/mungtaengi-admin-publish.lock")
BACKUP_BASE = Path("/var/backups/mungtaengi-apt-deploy")
DEPLOY_INFO = ROOT / "deploy-info.json"

EXPECTED_FPR = "18F1D7859B5F2D3276045394AC11CBFA485040E0"
EXPECTED_REPO = "opencard-memory/mungtaengi-apt"

WEB_FILES = {
    "index.html": 0o644,
    "style.css": 0o644,
    "app.js": 0o644,
    "favicon.svg": 0o644,
    "robots.txt": 0o644,
    "sitemap.xml": 0o644,
    "install.sh": 0o755,
    "mungtaengi.sources": 0o644,
}
KEY_FILES = {"mungtaengi-archive-keyring.gpg": 0o644, "mungtaengi-archive-keyring.asc": 0o644}
SERVER_FILES = {"publish.sh": 0o755, "nginx-apt.opencard.uk.conf": 0o644}

DEB_RE = re.compile(r"^mungtaengi-[a-z0-9][a-z0-9+.-]{0,80}_[0-9][A-Za-z0-9.+~:-]{0,126}_(all|amd64)\.deb$")
PKG_RE = re.compile(r"^mungtaengi-[a-z0-9][a-z0-9+.-]{0,80}$")
VER_RE = re.compile(r"^[0-9][A-Za-z0-9.+~:-]{0,126}$")

MAX_PAYLOAD = 64 * 1024 * 1024
MAX_EXTRACTED = 256 * 1024 * 1024
MAX_MEMBERS = 64


def log(msg):
    print(f"[deploy] {msg}", file=sys.stderr, flush=True)


def fail(msg):
    raise DeployError(msg)


class DeployError(Exception):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, env=None, timeout=120, check=False):
    p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env)
    if check and p.returncode != 0:
        raise DeployError(f"command failed ({p.returncode}): {' '.join(map(str, cmd))}: "
                          f"{p.stderr.decode(errors='replace')[-2000:]}")
    return p


def read_payload(path):
    p = Path(path)
    st = os.lstat(p)
    if not stat.S_ISREG(st.st_mode):
        fail("payload must be a regular file")
    if st.st_size == 0 or st.st_size > MAX_PAYLOAD:
        fail(f"payload size out of range: {st.st_size}")
    return p.read_bytes()


def extract_payload(data, dest):
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except (tarfile.TarError, OSError) as e:
        fail(f"payload is not a valid tar.gz: {e}")
    seen = set()
    total = 0
    count = 0
    with tf:
        for m in tf.getmembers():
            count += 1
            if count > MAX_MEMBERS:
                fail("too many payload members")
            name = m.name
            if name.startswith("./"):
                name = name[2:]
            if name.startswith("/"):
                fail(f"unsafe path: {name!r}")
            parts = name.split("/")
            if any(p in ("", ".", "..") for p in parts):
                fail(f"unsafe path: {name!r}")
            if not m.isfile() or m.issym() or m.islnk() or m.ischr() or m.isblk() or m.isfifo():
                fail(f"non-regular member rejected: {name!r}")
            if name in seen:
                fail(f"duplicate member: {name!r}")
            seen.add(name)
            if name == "manifest.json":
                pass
            elif len(parts) == 2 and parts[0] == "web" and parts[1] in WEB_FILES:
                pass
            elif len(parts) == 2 and parts[0] == "keys" and parts[1] in KEY_FILES:
                pass
            elif len(parts) == 2 and parts[0] == "server" and parts[1] in SERVER_FILES:
                pass
            elif len(parts) == 2 and parts[0] == "debs" and DEB_RE.match(parts[1]):
                pass
            else:
                fail(f"unexpected payload member: {name!r}")
            if m.size < 0 or m.size > MAX_PAYLOAD:
                fail(f"member too large: {name!r}")
            total += m.size
            if total > MAX_EXTRACTED:
                fail("payload expands too large")
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(m)
            if src is None:
                fail(f"cannot read member: {name!r}")
            with open(target, "wb") as out:
                shutil.copyfileobj(src, out, length=1 << 20)
            os.chmod(target, 0o600)
    return seen


def gpg_fingerprints(keyfile, tmp):
    home = tmp / "gpg-check"
    home.mkdir(exist_ok=True)
    os.chmod(home, 0o700)
    env = dict(os.environ, GNUPGHOME=str(home), LC_ALL="C")
    p = run(["gpg", "--batch", "--no-tty", "--with-colons", "--show-keys", str(keyfile)], env=env, timeout=60)
    if p.returncode != 0:
        fail(f"invalid GPG key file {keyfile.name}: {p.stderr.decode(errors='replace')[-300:]}")
    fprs = []
    for line in p.stdout.decode(errors="replace").splitlines():
        cols = line.split(":")
        if cols[0] == "fpr" and cols[9]:
            fprs.append(cols[9])
    return fprs


def parse_control_fields(text):
    fields = {}
    key = None
    for line in text.splitlines():
        if not line.strip():
            key = None
            continue
        if line[0] in " \t" and key:
            fields[key] += "\n" + line
        elif ":" in line:
            k, v = line.split(":", 1)
            key = k.strip()
            fields[key] = v.strip()
    return fields


def deb_fields(deb):
    p = run(["dpkg-deb", "--field", str(deb)], timeout=60, check=True)
    return parse_control_fields(p.stdout.decode(errors="replace"))


def deb_tree(deb, dest):
    dest.mkdir(parents=True, exist_ok=True)
    run(["dpkg-deb", "-x", str(deb), str(dest)], timeout=60, check=True)
    tree = {}
    for dirpath, dirnames, filenames in os.walk(dest):
        dirnames.sort()
        for fn in sorted(filenames):
            f = Path(dirpath) / fn
            st = os.lstat(f)
            rel = str(f.relative_to(dest))
            if stat.S_ISLNK(st.st_mode):
                tree[rel] = ("link", os.readlink(f))
            else:
                tree[rel] = ("file", stat.S_IMODE(st.st_mode), sha256_file(f))
    return tree


def validate(dest, data):
    """Validate payload structure. Returns manifest dict."""
    manifest_path = dest / "manifest.json"
    if not manifest_path.is_file():
        fail("manifest.json missing")
    try:
        manifest = json.loads(manifest_path.read_text())
    except Exception as e:
        fail(f"manifest.json invalid JSON: {e}")
    if manifest.get("schema") != 1:
        fail(f"unsupported manifest schema: {manifest.get('schema')!r}")
    if manifest.get("repository") != EXPECTED_REPO:
        fail(f"unexpected repository: {manifest.get('repository')!r}")
    if manifest.get("fingerprint") != EXPECTED_FPR:
        fail("manifest fingerprint does not match pinned archive key fingerprint")
    commit = str(manifest.get("commit") or "")
    if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        fail(f"invalid commit id: {commit!r}")

    listed = {}
    for rel, meta in (manifest.get("files") or {}).items():
        listed[rel] = meta
    packages = manifest.get("packages") or []
    if not isinstance(packages, list) or not packages:
        fail("manifest has no packages")
    if len(packages) > 32:
        fail("too many packages in manifest")

    # manifest files must exist in payload with matching hashes
    for rel, meta in listed.items():
        f = dest / rel
        if rel not in POD_ALLOWED:
            fail(f"manifest lists unexpected file: {rel!r}")
        if not f.is_file():
            fail(f"manifest file missing from payload: {rel!r}")
        if sha256_file(f) != meta.get("sha256"):
            fail(f"sha256 mismatch for {rel}")
    # every payload file except debs must be listed
    for req in (list(f"web/{n}" for n in WEB_FILES) + list(f"keys/{n}" for n in KEY_FILES)
                + list(f"server/{n}" for n in SERVER_FILES)):
        if req not in listed:
            fail(f"required file missing: {req}")

    # GPG public keys must both belong to pinned fingerprint
    for name in KEY_FILES:
        f = dest / "keys" / name
        fprs = gpg_fingerprints(f, dest)
        if EXPECTED_FPR not in fprs:
            fail(f"{name} does not contain pinned fingerprint {EXPECTED_FPR}")
        if any(x != EXPECTED_FPR for x in fprs):
            fail(f"{name} contains unexpected extra keys")

    # nginx conf sanity
    conf = (dest / "server" / "nginx-apt.opencard.uk.conf").read_text(errors="replace")
    for needle in ("server_name apt.opencard.uk;", "root /srv/mungtaengi-apt;", "127.0.0.1:8089"):
        if needle not in conf:
            fail(f"nginx conf sanity check failed: missing {needle!r}")
    if "proxy_pass" in conf and "deb.debian.org" not in conf:
        fail("nginx conf contains unexpected proxy_pass")

    # publish.sh syntax
    p = run(["bash", "-n", str(dest / "server" / "publish.sh")], timeout=30)
    if p.returncode != 0:
        fail("server/publish.sh failed bash -n")

    # deb files
    deb_dir = dest / "debs"
    deb_names = sorted(x.name for x in deb_dir.iterdir()) if deb_dir.is_dir() else []
    pkg_by_file = {}
    for entry in packages:
        fn = entry.get("filename", "")
        if not DEB_RE.match(fn):
            fail(f"invalid deb filename in manifest: {fn!r}")
        if fn in pkg_by_file:
            fail(f"duplicate package in manifest: {fn}")
        pkg_by_file[fn] = entry
        f = deb_dir / fn
        if not f.is_file():
            fail(f"deb missing from payload: {fn}")
        if sha256_file(f) != entry.get("sha256"):
            fail(f"deb sha256 mismatch: {fn}")
        fields = deb_fields(f)
        name, ver, arch = fields.get("Package", ""), fields.get("Version", ""), fields.get("Architecture", "")
        if not PKG_RE.match(name) or not VER_RE.match(ver) or arch not in ("all", "amd64"):
            fail(f"invalid deb metadata in {fn}: {name} {ver} {arch}")
        if f"{name}_{ver}_{arch}.deb" != fn:
            fail(f"deb filename does not match control fields: {fn} vs {name}_{ver}_{arch}")
        if entry.get("name") != name or entry.get("version") != ver or entry.get("architecture") != arch:
            fail(f"manifest package entry mismatch for {fn}")
    if sorted(pkg_by_file) != deb_names:
        fail("payload debs/ contents differ from manifest packages")
    return manifest


POD_ALLOWED = (set(f"web/{n}" for n in WEB_FILES) | set(f"keys/{n}" for n in KEY_FILES)
               | set(f"server/{n}" for n in SERVER_FILES))


def equiv_debs(existing, incoming, tmp):
    """Same package version rebuilt: compare extracted contents + control fields
    (ignoring Installed-Size, which depends on the build filesystem)."""
    try:
        fa, fb = deb_fields(existing), deb_fields(incoming)
        fa.pop("Installed-Size", None)
        fb.pop("Installed-Size", None)
        if fa != fb:
            return False
        t1, t2 = tmp / "eq-a", tmp / "eq-b"
        shutil.rmtree(t1, ignore_errors=True)
        shutil.rmtree(t2, ignore_errors=True)
        return deb_tree(existing, t1) == deb_tree(incoming, t2)
    except Exception:
        return False


class FileLock:
    def __init__(self, path, timeout=120):
        self.path = path
        self.timeout = timeout
        self.fh = None

    def __enter__(self):
        self.fh = open(self.path, "w")
        deadline = time.time() + self.timeout
        while True:
            try:
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.time() > deadline:
                    raise DeployError("repository lock timeout (another publish is running)")
                time.sleep(1)

    def __exit__(self, *exc):
        try:
            fcntl.flock(self.fh, fcntl.LOCK_UN)
        finally:
            self.fh.close()


def atomic_write(path, data, mode):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def backup_file(src, backup_dir, rel):
    if src.exists():
        dst = backup_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def exchange_dirs(a, b):
    libc = ctypes.CDLL(None, use_errno=True)
    fn = libc.renameat2
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(-100, os.fsencode(a), -100, os.fsencode(b), 2):
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def apply(manifest, dest, dry_run=False):
    commit = manifest["commit"]
    packages = manifest["packages"]
    summary = {
        "ok": True,
        "commit": commit,
        "run_id": str(manifest.get("run_id") or ""),
        "web": {"updated": [], "unchanged": []},
        "keys": {"updated": [], "unchanged": []},
        "publish_sh_updated": False,
        "nginx_conf_updated": False,
        "nginx_reloaded": False,
        "packages": {"added": [], "replaced": [], "unchanged": [], "kept_equivalent": []},
        "published": False,
        "signature": "not-checked",
        "release_date": None,
        "package_count": None,
        "deploy_info_written": False,
        "backup": None,
        "warnings": [],
    }
    warnings = summary["warnings"]

    if dry_run:
        # compare only
        for name in WEB_FILES:
            live = ROOT / name
            new = (dest / "web" / name).read_bytes()
            if not live.is_file() or live.read_bytes() != new:
                summary["web"]["updated"].append(name)
            else:
                summary["web"]["unchanged"].append(name)
        for name in KEY_FILES:
            live = ROOT / name
            new = (dest / "keys" / name).read_bytes()
            if not live.is_file() or live.read_bytes() != new:
                summary["keys"]["updated"].append(name)
            else:
                summary["keys"]["unchanged"].append(name)
        summary["publish_sh_updated"] = (not PUBLISH.is_file()
                                         or PUBLISH.read_bytes() != (dest / "server" / "publish.sh").read_bytes())
        summary["nginx_conf_updated"] = (not NGINX_SITE.is_file()
                                         or NGINX_SITE.read_bytes() != (dest / "server" / "nginx-apt.opencard.uk.conf").read_bytes())
        for entry in packages:
            name, ver, arch, fn = entry["name"], entry["version"], entry["architecture"], entry["filename"]
            live = ROOT / "pool" / "main" / name[0] / name / fn
            new = dest / "debs" / fn
            if not live.exists():
                summary["packages"]["added"].append(fn)
            elif sha256_file(live) == sha256_file(new):
                summary["packages"]["unchanged"].append(fn)
            elif equiv_debs(live, new, dest):
                summary["packages"]["kept_equivalent"].append(fn)
            else:
                summary["packages"]["replaced"].append(fn)
        summary["dry_run"] = True
        return summary

    if os.geteuid() != 0:
        fail("must run as root (sudo)")

    changed_any = False

    # ---- web + keys (atomic, backup previous) ----
    def sync_static(src_dir, targets, group):
        nonlocal changed_any
        for name, mode in targets.items():
            new_bytes = (dest / src_dir / name).read_bytes()
            live = ROOT / name
            if live.is_file() and live.read_bytes() == new_bytes and stat.S_IMODE(live.stat().st_mode) == mode:
                summary[group]["unchanged"].append(name)
                continue
            backup_file(live, backup_dir, name)
            atomic_write(live, new_bytes, mode)
            summary[group]["updated"].append(name)
            changed_any = True

    backup_dir = None

    def ensure_backup():
        nonlocal backup_dir
        if backup_dir is None:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup_dir = BACKUP_BASE / f"{stamp}-{commit[:8]}"
            backup_dir.mkdir(parents=True, exist_ok=True)
            summary["backup"] = str(backup_dir)
        return backup_dir

    # create the backup directory before touching anything (empty ones are removed at the end)
    ensure_backup()

    sync_static("web", WEB_FILES, "web")
    sync_static("keys", KEY_FILES, "keys")

    # ---- publish.sh ----
    new_publish = (dest / "server" / "publish.sh").read_bytes()
    if not PUBLISH.is_file() or PUBLISH.read_bytes() != new_publish:
        backup_file(PUBLISH, backup_dir, "opt-mungtaengi-apt/publish.sh")
        atomic_write(PUBLISH, new_publish, 0o755)
        summary["publish_sh_updated"] = True
        changed_any = True

    # ---- pool merge + atomic publish ----
    todo = []  # (entry, live_path, incoming_path, action)
    for entry in packages:
        name, fn = entry["name"], entry["filename"]
        live = ROOT / "pool" / "main" / name[0] / name / fn
        new = dest / "debs" / fn
        if not live.exists():
            todo.append((entry, live, new, "added"))
        elif sha256_file(live) == sha256_file(new):
            summary["packages"]["unchanged"].append(fn)
        elif equiv_debs(live, new, dest):
            summary["packages"]["kept_equivalent"].append(fn)
            warnings.append(f"{fn}: 동일 내용 재빌드 — 기존 파일 유지")
        else:
            todo.append((entry, live, new, "replaced"))
            warnings.append(f"{fn}: 같은 버전인데 내용이 달라 교체합니다 — VERSION 파일을 올리는 걸 권장합니다")

    if todo:
        tmp_root = Path(tempfile.mkdtemp(prefix=".mungtaengi-deploy-", dir="/srv"))
        try:
            repo = tmp_root / "repo"
            repo.mkdir()
            log("pool 스냅샷 하드링크 복사")
            shutil.copytree(ROOT / "pool", repo / "pool", copy_function=os.link)
            for entry, live, new, action in todo:
                rel = Path("pool") / "main" / entry["name"][0] / entry["name"] / entry["filename"]
                target = repo / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    os.unlink(target)  # hardlink from live pool; unlink only the temp link
                shutil.copyfile(new, target)
                os.chmod(target, 0o644)
            env = {
                "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "HOME": "/root",
                "APT_ROOT": str(repo),
                "MUNGTAENGI_GNUPGHOME": str(GNUPGHOME),
                "MUNGTAENGI_KEY_ID": EXPECTED_FPR,
            }
            log("publish.sh 실행 (임시 저장소에서 인덱스·서명 생성)")
            p = run([str(PUBLISH)], env=env, timeout=120)
            if p.returncode != 0:
                fail("publish.sh failed: " + (p.stderr.decode(errors="replace") + p.stdout.decode(errors="replace"))[-2000:])

            # verify signature + contents
            live_keyring = ROOT / "mungtaengi-archive-keyring.gpg"
            p = run(["gpgv", "--keyring", str(live_keyring), str(repo / "dists/stable/InRelease")], timeout=60)
            if p.returncode != 0:
                fail("gpgv verification of staged InRelease failed: " + p.stderr.decode(errors="replace")[-500:])
            if sha256_file(repo / "mungtaengi-archive-keyring.gpg") != sha256_file(live_keyring):
                fail("publish.sh exported a different archive key; manual review required")
            packages_txt = (repo / "dists/stable/main/binary-amd64/Packages").read_text()
            stanzas = [s for s in packages_txt.split("\n\n") if s.strip()]
            for entry, live, new, action in todo:
                rel = f"pool/main/{entry['name'][0]}/{entry['name']}/{entry['filename']}"
                sha = entry["sha256"]
                ok = any((f"Filename: {rel}\n" in (s + "\n")) and (f"SHA256: {sha}" in s) for s in stanzas)
                if not ok:
                    fail(f"new package missing from signed index: {rel}")

            # commit pool changes
            for entry, live, new, action in todo:
                live.parent.mkdir(parents=True, exist_ok=True)
                if action == "added":
                    os.link(repo / "pool" / "main" / entry["name"][0] / entry["name"] / entry["filename"], live)
                    summary["packages"]["added"].append(entry["filename"])
                else:
                    backup_file(live, backup_dir, f"pool/main/{entry['name'][0]}/{entry['name']}/{entry['filename']}")
                    fd, tmpf = tempfile.mkstemp(prefix=".deb.tmp-", dir=str(live.parent))
                    os.close(fd)
                    shutil.copyfile(new, tmpf)
                    os.chmod(tmpf, 0o644)
                    os.replace(tmpf, live)
                    summary["packages"]["replaced"].append(entry["filename"])
                changed_any = True

            # backup live dists then atomic exchange
            shutil.copytree(ROOT / "dists", backup_dir / "dists")
            try:
                exchange_dirs(ROOT / "dists", repo / "dists")
            except OSError as e:
                if e.errno in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
                    old = tmp_root / "dists-old"
                    os.rename(ROOT / "dists", old)
                    os.rename(repo / "dists", ROOT / "dists")
                    log("renameat2 exchange 미지원 → rename 폴백 사용")
                else:
                    raise
            log("dists 원자적 교체 완료")
            summary["published"] = True
            summary["signature"] = "verified"
            summary["package_count"] = len(stanzas)
            m = re.search(r"^Date: (.+)$", (ROOT / "dists/stable/Release").read_text(), re.M)
            summary["release_date"] = m.group(1).strip() if m else None
            # keyring exported by publish.sh should equal repo key files
            for name in KEY_FILES:
                live = ROOT / name
                if live.is_file() and live.read_bytes() != (dest / "keys" / name).read_bytes():
                    log(f"경고: publish.sh 가 내보낸 {name} 이 저장소 키 파일과 다릅니다")
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
    else:
        # nothing to publish; read current metadata
        try:
            pkgs_txt = (ROOT / "dists/stable/main/binary-amd64/Packages").read_text()
            summary["package_count"] = sum(1 for l in pkgs_txt.splitlines() if l.startswith("Package: "))
            m = re.search(r"^Date: (.+)$", (ROOT / "dists/stable/Release").read_text(), re.M)
            summary["release_date"] = m.group(1).strip() if m else None
        except OSError:
            pass

    # ---- nginx conf (last, only after repository succeeded) ----
    new_conf = (dest / "server" / "nginx-apt.opencard.uk.conf").read_bytes()
    if not NGINX_SITE.is_file() or NGINX_SITE.read_bytes() != new_conf:
        backup_file(NGINX_SITE, backup_dir, "nginx/apt.opencard.uk.conf")
        atomic_write(NGINX_SITE, new_conf, 0o644)
        p = run(["nginx", "-t"], timeout=30)
        if p.returncode != 0:
            # rollback
            old = backup_dir / "nginx" / "apt.opencard.uk.conf"
            if old.is_file():
                atomic_write(NGINX_SITE, old.read_bytes(), 0o644)
            else:
                NGINX_SITE.unlink(missing_ok=True)
            fail("nginx -t failed; configuration rolled back: " + p.stderr.decode(errors="replace")[-800:])
        p = run(["systemctl", "reload", "nginx"], timeout=30)
        if p.returncode != 0:
            fail("systemctl reload nginx failed: " + p.stderr.decode(errors="replace")[-500:])
        summary["nginx_conf_updated"] = True
        summary["nginx_reloaded"] = True
        changed_any = True

    # ---- deploy-info.json ----
    info = {
        "repository": EXPECTED_REPO,
        "commit": commit,
        "ref": manifest.get("ref"),
        "event": manifest.get("event"),
        "run_id": str(manifest.get("run_id") or ""),
        "run_number": str(manifest.get("run_number") or ""),
        "deployed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "packages": [{"name": e["name"], "version": e["version"],
                      "architecture": e["architecture"], "sha256": e["sha256"]} for e in packages],
    }
    atomic_write(DEPLOY_INFO, (json.dumps(info, ensure_ascii=False, indent=2) + "\n").encode(), 0o644)
    summary["deploy_info_written"] = True

    # cleanup old backups (keep newest 30)
    try:
        bdirs = sorted([d for d in BACKUP_BASE.iterdir() if d.is_dir()], key=lambda d: d.name)
        for d in bdirs[:-30]:
            shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass

    if not changed_any:
        # keep backup dir only if it has content; remove empty dir
        try:
            if backup_dir and backup_dir.exists() and not any(backup_dir.iterdir()):
                backup_dir.rmdir()
                summary["backup"] = None
        except OSError:
            pass

    return summary


def load_manifest_only(dest):
    return json.loads((dest / "manifest.json").read_text())


def main():
    args = sys.argv[1:]
    dry_run = False
    if args and args[0] == "--dry-run":
        dry_run = True
        args = args[1:]
    if len(args) != 1:
        print("usage: mungtaengi-apt-deploy [--dry-run] <payload.tar.gz>", file=sys.stderr)
        return 2
    payload = args[0]
    data = read_payload(payload)
    # spooled payload (sudo wrapper temp file) is removed right after reading
    if not dry_run:
        try:
            os.unlink(payload)
        except OSError:
            pass
    tmp = Path(tempfile.mkdtemp(prefix="mungtaengi-apt-payload-"))
    try:
        os.chmod(tmp, 0o700)
        extract_payload(data, tmp)
        manifest = validate(tmp, data)
        if dry_run:
            result = apply(manifest, tmp, dry_run=True)
        else:
            with FileLock(LOCK_PATH, timeout=120):
                result = apply(manifest, tmp, dry_run=False)
        print("MUNGTAENGI_DEPLOY_RESULT " + json.dumps(result, ensure_ascii=True, separators=(",", ":")), flush=True)
        return 0
    except DeployError as e:
        err = {"ok": False, "error": str(e)}
        print(f"[deploy] ERROR: {e}", file=sys.stderr, flush=True)
        print("MUNGTAENGI_DEPLOY_RESULT " + json.dumps(err, ensure_ascii=True, separators=(",", ":")), flush=True)
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
