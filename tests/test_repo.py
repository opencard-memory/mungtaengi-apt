#!/usr/bin/env python3
"""뭉탱이 APT 저장소 로컬 테스트 (root·네트워크 불필요).

실행: python3 -m unittest discover -s tests -v
gpg 가 없는 환경에서는 GPG 관련 테스트만 건너뛴다.
"""
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RECEIVER = ROOT / "server" / "mungtaengi-apt-deploy.py"
HAS_GPG = shutil.which("gpg") is not None
HAS_DPKG = shutil.which("dpkg-deb") is not None
FPR = "18F1D7859B5F2D3276045394AC11CBFA485040E0"


def run(cmd, env=None, check=True):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(cmd, cwd=str(ROOT), env=e, capture_output=True, text=True, check=check)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def result_json(stdout):
    lines = [l.strip() for l in stdout.replace("\r", "").splitlines() if l.startswith("MUNGTAENGI_DEPLOY_RESULT ")]
    assert lines, f"no result line in output:\n{stdout}"
    return json.loads(lines[-1][len("MUNGTAENGI_DEPLOY_RESULT "):])


@unittest.skipUnless(HAS_DPKG, "dpkg-deb 필요")
class RepoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="mta-test-"))
        cls.dist = cls.tmp / "dist"
        cls.env = {
            "DIST_DIR": str(cls.dist),
            "GITHUB_SHA": "a" * 40,
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_RUN_ID": "12345",
            "GITHUB_RUN_NUMBER": "7",
            "GITHUB_EVENT_NAME": "push",
        }
        run(["bash", "scripts/build-debs.sh"], env=cls.env)
        run(["bash", "scripts/make-payload.sh", str(cls.dist / "deploy-payload.tar.gz")], env=cls.env)
        cls.payload = cls.dist / "deploy-payload.tar.gz"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_shell_syntax(self):
        scripts = ["scripts/build-debs.sh", "scripts/make-payload.sh", "scripts/deploy.sh",
                   "scripts/healthcheck.sh", "scripts/security-scan.sh",
                   "server/publish.sh", "server/mungtaengi-apt-deploy-recv", "web/install.sh"]
        for s in scripts:
            p = subprocess.run(["bash", "-n", s], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, f"bash -n failed for {s}: {p.stderr}")

    def test_package_versions_match_version_files(self):
        expect = {
            "mungtaengi-archive-keyring": (ROOT / "packages/mungtaengi-archive-keyring/VERSION").read_text().strip(),
            "mungtaengi-release": (ROOT / "packages/mungtaengi-release/VERSION").read_text().strip(),
            "mungtaengi-updater": (ROOT / "packages/mungtaengi-updater/VERSION").read_text().strip(),
        }
        for name, ver in expect.items():
            deb = self.dist / "pool" / "main" / "m" / name / f"{name}_{ver}_all.deb"
            self.assertTrue(deb.is_file(), f"missing {deb}")
            out = run(["dpkg-deb", "--field", str(deb), "Package", "Version", "Architecture"]).stdout
            fields = dict(l.split(": ", 1) for l in out.splitlines())
            self.assertEqual(fields["Package"], name)
            self.assertEqual(fields["Version"], ver)
            self.assertEqual(fields["Architecture"], "all")

    def test_updater_package_contents(self):
        ver = (ROOT / "packages/mungtaengi-updater/VERSION").read_text().strip()
        deb = self.dist / "pool/main/m/mungtaengi-updater" / f"mungtaengi-updater_{ver}_all.deb"
        listing = run(["dpkg-deb", "--contents", str(deb)]).stdout
        for needle in ("/usr/bin/mungtaengi-updater", "/usr/lib/mungtaengi-updater/apply-updates.sh",
                       "/usr/share/applications/mungtaengi-updater.desktop",
                       "/usr/share/icons/hicolor/scalable/apps/mungtaengi-updater.svg",
                       "/usr/share/polkit-1/actions/uk.opencard.mungtaengi.updater.policy"):
            self.assertIn(needle, listing)
        doc = self.tmp / "extract-doc"
        shutil.rmtree(doc, ignore_errors=True)
        run(["dpkg-deb", "-x", str(deb), str(doc)])
        readme = (doc / "usr/share/doc/mungtaengi-updater/README").read_text()
        self.assertIn(f"mungtaengi-updater {ver}", readme)
        # polkit 정책: pkexec 가 /usr/lib/mungtaengi-updater/apply-updates.sh 에 매핑되는 액션
        policy = (doc / "usr/share/polkit-1/actions/uk.opencard.mungtaengi.updater.policy")
        root = ET.parse(policy).getroot()
        action = root.find("action")
        self.assertEqual(action.get("id"), "uk.opencard.mungtaengi.updater.apply")
        ann = {a.get("key"): (a.text or "").strip() for a in action.findall("annotate")}
        self.assertEqual(ann.get("org.freedesktop.policykit.exec.path"),
                         "/usr/lib/mungtaengi-updater/apply-updates.sh")
        self.assertEqual(ann.get("org.freedesktop.policykit.exec.allow_gui"), "true")
        self.assertEqual(action.find("defaults/allow_active").text, "auth_admin_keep")
        # updater 스크립트의 버전 표기와 VERSION 파일 일치
        updater_src = (ROOT / "packages/mungtaengi-updater/files/mungtaengi-updater").read_text()
        self.assertIn(f'__version__ = "{ver}"', updater_src)

    def test_keyring_package_contains_keyring_and_sources(self):
        ver = (ROOT / "packages/mungtaengi-archive-keyring/VERSION").read_text().strip()
        deb = self.dist / "pool/main/m/mungtaengi-archive-keyring" / f"mungtaengi-archive-keyring_{ver}_all.deb"
        listing = run(["dpkg-deb", "--contents", str(deb)]).stdout
        self.assertIn("/usr/share/keyrings/mungtaengi-archive-keyring.gpg", listing)
        self.assertIn("/usr/share/keyrings/mungtaengi-archive-keyring.asc", listing)
        self.assertIn("/etc/apt/sources.list.d/mungtaengi.sources", listing)

    def test_payload_members_and_manifest(self):
        with tarfile.open(self.payload, "r:gz") as tf:
            names = sorted(m.name for m in tf.getmembers())
            manifest = json.loads(tf.extractfile("manifest.json").read())
        self.assertEqual(names, sorted(
            ["manifest.json",
             "web/index.html", "web/style.css", "web/app.js", "web/favicon.svg", "web/robots.txt",
             "web/sitemap.xml", "web/install.sh", "web/mungtaengi.sources",
             "keys/mungtaengi-archive-keyring.gpg", "keys/mungtaengi-archive-keyring.asc",
             "server/publish.sh", "server/nginx-apt.opencard.uk.conf"]
            + [f"debs/{p['filename']}" for p in manifest["packages"]]))
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(manifest["repository"], "opencard-memory/mungtaengi-apt")
        self.assertEqual(manifest["fingerprint"], FPR)
        self.assertEqual(manifest["commit"], "a" * 40)
        self.assertEqual(manifest["run_id"], "12345")
        self.assertEqual(len(manifest["packages"]), 3)
        for p in manifest["packages"]:
            self.assertRegex(p["filename"], r"^mungtaengi-[a-z0-9][a-z0-9+.-]*_[0-9][A-Za-z0-9.+~:-]*_(all|amd64)\.deb$")
            self.assertEqual(p["sha256"], sha256(self.dist / "pool/main/m" / p["name"] / p["filename"]))

    def test_nginx_conf_has_deploy_info_and_relays(self):
        conf = (ROOT / "server/nginx-apt.opencard.uk.conf").read_text()
        self.assertIn("location = /deploy-info.json", conf)
        self.assertIn("server_name apt.opencard.uk;", conf)
        self.assertIn("root /srv/mungtaengi-apt;", conf)
        self.assertIn("location ^~ /debian/", conf)
        self.assertIn("location ^~ /debian-security/", conf)
        self.assertIn("proxy_pass https://deb.debian.org/debian/;", conf)

    def test_sources_and_install_script(self):
        src = (ROOT / "web/mungtaengi.sources").read_text()
        for line in ("Types: deb", "URIs: https://apt.opencard.uk", "Suites: stable", "Components: main",
                     "Architectures: amd64", "Signed-By: /usr/share/keyrings/mungtaengi-archive-keyring.gpg"):
            self.assertIn(line, src.splitlines())
        inst = (ROOT / "web/install.sh").read_text()
        self.assertIn("https://apt.opencard.uk", inst)
        self.assertIn("/usr/share/keyrings/mungtaengi-archive-keyring.gpg", inst)

    def test_updater_authentication_helpers(self):
        """polkit/sudo 폴백 판단 순수 함수 단위 테스트."""
        path = ROOT / "packages/mungtaengi-updater/files/mungtaengi-updater"
        spec = importlib.util.spec_from_loader("mungtaengi_updater", importlib.machinery.SourceFileLoader("mungtaengi_updater", str(path)))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # 사용자가 polkit 인증 창을 취소한 경우 → sudo 비밀번호 창으로 넘어가지 않고 취소 처리
        cancel_msg = "Error executing command as another user: Request dismissed"
        self.assertTrue(mod.pkexec_was_cancelled(126, cancel_msg))
        self.assertFalse(mod.pkexec_result_is_polkit_failure(126, cancel_msg))
        # 에이전트가 없어 /dev/tty 폴백하다 실패한 경우(실제 제보 증상) → sudo 폴백
        tty_msg = ("authentication agent: Error opening current controlling terminal for the process "
                   "('/dev/tty'): No such device or address")
        self.assertTrue(mod.pkexec_result_is_polkit_failure(127, tty_msg))
        self.assertTrue(mod.pkexec_result_is_polkit_failure(126, "Error executing command as another user: Not authorized"))
        # 헬퍼(apt) 자체 실패는 sudo 로 재실행하지 않는다
        self.assertFalse(mod.pkexec_result_is_polkit_failure(100, "E: Unable to fetch some archives"))

        self.assertTrue(mod.sudo_needs_password("sudo: a password is required"))
        self.assertFalse(mod.sudo_needs_password("sudo: kane is not in the sudoers file."))

        # 에이전트 바이너리 탐색 (실제 존재하는 경로만 선택)
        with mock.patch.object(mod, "POLKIT_AGENT_BINARIES", ("/nonexistent/agent", sys.executable)), \
                mock.patch.object(mod.shutil, "which", return_value=None):
            self.assertEqual(mod.find_polkit_agent_binary(), sys.executable)
        with mock.patch.object(mod, "POLKIT_AGENT_BINARIES", ("/nonexistent/agent",)), \
                mock.patch.object(mod.shutil, "which", return_value=None):
            self.assertIsNone(mod.find_polkit_agent_binary())

    def test_landing_points_to_this_repo(self):
        html = (ROOT / "web/index.html").read_text()
        self.assertIn("https://github.com/opencard-memory/mungtaengi-apt", html)
        self.assertNotIn("mungtangei-linux", html)

    def test_security_scan_passes(self):
        p = run(["bash", "scripts/security-scan.sh"])
        self.assertIn("PASS security-scan", p.stdout)

    @unittest.skipUnless(HAS_GPG, "gpg 필요")
    def test_public_keys_are_public_only(self):
        for k in ("keys/mungtaengi-archive-keyring.gpg", "keys/mungtaengi-archive-keyring.asc"):
            out = run(["gpg", "--batch", "--with-colons", "--show-keys", k]).stdout
            self.assertNotIn("\nsec:", "\n" + out)
            self.assertIn(FPR, out)
        asc = (ROOT / "keys/mungtaengi-archive-keyring.asc").read_text()
        self.assertTrue(asc.startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----"))

    @unittest.skipUnless(HAS_GPG, "gpg 필요")
    def test_receiver_dry_run_ok(self):
        p = run(["python3", str(RECEIVER), "--dry-run", str(self.payload)], check=False)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        res = result_json(p.stdout)
        self.assertTrue(res["ok"])
        self.assertTrue(res["dry_run"])
        pkg = res["packages"]
        self.assertEqual(len(pkg["added"]) + len(pkg["unchanged"]) + len(pkg["kept_equivalent"]) + len(pkg["replaced"]), 3)
        unknown = set(res["web"]["updated"]) | set(res["web"]["unchanged"])
        self.assertTrue(unknown <= {"index.html", "style.css", "app.js", "favicon.svg", "robots.txt",
                                    "sitemap.xml", "install.sh", "mungtaengi.sources"})

    def _rebuild_tar(self, mutate_fn):
        work = self.tmp / "repack"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        with tarfile.open(self.payload, "r:gz") as tf:
            tf.extractall(work)
        mutate_fn(work)
        out = self.tmp / "tampered.tar.gz"
        with tarfile.open(out, "w:gz") as tf:
            for f in sorted(work.rglob("*")):
                if f.is_file():
                    tf.add(f, arcname=str(f.relative_to(work)))
        return out

    def test_receiver_rejects_tampered_file(self):
        def mutate(work):
            p = work / "web/index.html"
            p.write_bytes(p.read_bytes() + b"<!-- tampered -->")
        bad = self._rebuild_tar(mutate)
        p = run(["python3", str(RECEIVER), "--dry-run", str(bad)], check=False)
        self.assertNotEqual(p.returncode, 0)
        res = result_json(p.stdout)
        self.assertFalse(res["ok"])
        self.assertIn("sha256 mismatch", res["error"])

    def test_receiver_rejects_path_traversal_and_symlink(self):
        # path traversal
        out = self.tmp / "evil.tar.gz"
        with tarfile.open(out, "w:gz") as tf:
            info = tarfile.TarInfo("../evil.txt")
            data = b"x"
            info.size = len(data)
            import io
            tf.addfile(info, io.BytesIO(data))
        p = run(["python3", str(RECEIVER), "--dry-run", str(out)], check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unsafe path", result_json(p.stdout)["error"])
        # symlink
        out2 = self.tmp / "evil2.tar.gz"
        with tarfile.open(out2, "w:gz") as tf:
            info = tarfile.TarInfo("web/index.html")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)
        p = run(["python3", str(RECEIVER), "--dry-run", str(out2)], check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("non-regular", result_json(p.stdout)["error"])

    def test_receiver_rejects_unlisted_file(self):
        def mutate(work):
            (work / "web/extra.html").write_text("hi")
        bad = self._rebuild_tar(mutate)
        p = run(["python3", str(RECEIVER), "--dry-run", str(bad)], check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unexpected payload member", result_json(p.stdout)["error"])


if __name__ == "__main__":
    unittest.main()
