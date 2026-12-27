#!/usr/bin/env python3
"""뭉탱이 APT 저장소 로컬 테스트 (root·네트워크 불필요).

실행: python3 -m unittest discover -s tests -v
gpg 가 없는 환경에서는 GPG 관련 테스트만 건너뛴다.
"""
import ast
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
                   "server/publish.sh", "server/mungtaengi-apt-deploy-recv", "web/install.sh",
                   "packages/mungtaengi-updater/files/apply-updates.sh",
                   "packages/mungtaengi-updater/files/check-updates.sh",
                   "packages/mungtaengi-defender/files/mungtaengi-uac.sh",
                   "packages/mungtaengi-defender/files/mungtaengi-uac-sudo-askpass",
                   "packages/mungtaengi-defender/postinst",
                   "packages/mungtaengi-defender/postrm"]
        for s in scripts:
            p = subprocess.run(["bash", "-n", s], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, f"bash -n failed for {s}: {p.stderr}")

    def test_package_versions_match_version_files(self):
        expect = {
            "mungtaengi-archive-keyring": (ROOT / "packages/mungtaengi-archive-keyring/VERSION").read_text().strip(),
            "mungtaengi-release": (ROOT / "packages/mungtaengi-release/VERSION").read_text().strip(),
            "mungtaengi-updater": (ROOT / "packages/mungtaengi-updater/VERSION").read_text().strip(),
            "mungtaengi-defender": (ROOT / "packages/mungtaengi-defender/VERSION").read_text().strip(),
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
        contents = run(["dpkg-deb", "--contents", str(deb)]).stdout
        listing = contents
        for needle in ("/usr/bin/mungtaengi-updater", "/usr/lib/mungtaengi-updater/apply-updates.sh",
                       "/usr/lib/mungtaengi-updater/check-updates.sh",
                       "/usr/share/applications/mungtaengi-updater.desktop",
                       "/etc/xdg/autostart/mungtaengi-updater-autostart.desktop",
                       "/usr/share/icons/hicolor/scalable/apps/mungtaengi-updater.svg",
                       "/usr/share/polkit-1/actions/uk.opencard.mungtaengi.updater.policy",
                       "/usr/share/polkit-1/actions/uk.opencard.mungtaengi.updater.check.policy",
                       "/etc/sudoers.d/mungtaengi-updater-check"):
            self.assertIn(needle, listing)
        # sudoers 폴백 규칙은 0440 이어야 한다
        sudoers_lines = [l for l in contents.splitlines() if l.endswith("etc/sudoers.d/mungtaengi-updater-check")]
        self.assertEqual(len(sudoers_lines), 1)
        self.assertRegex(sudoers_lines[0], r"^-r--r-----\s")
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
        # 백그라운드 확인 정책: 무인증(allow_active=yes)으로 check-updates.sh 에 매핑
        cpolicy = (doc / "usr/share/polkit-1/actions/uk.opencard.mungtaengi.updater.check.policy")
        croot = ET.parse(cpolicy).getroot()
        caction = croot.find("action")
        self.assertEqual(caction.get("id"), "uk.opencard.mungtaengi.updater.check")
        cann = {a.get("key"): (a.text or "").strip() for a in caction.findall("annotate")}
        self.assertEqual(cann.get("org.freedesktop.policykit.exec.path"),
                         "/usr/lib/mungtaengi-updater/check-updates.sh")
        self.assertEqual(caction.find("defaults/allow_active").text, "yes")
        self.assertEqual(caction.find("defaults/allow_inactive").text, "no")
        self.assertEqual(caction.find("defaults/allow_any").text, "no")
        # 자동 시작 데스크톱 엔트리
        auto = (doc / "etc/xdg/autostart/mungtaengi-updater-autostart.desktop").read_text()
        self.assertIn("Exec=/usr/bin/mungtaengi-updater --autostart", auto.splitlines())
        self.assertIn("X-GNOME-Autostart-enabled=true", auto.splitlines())
        self.assertIn("Hidden=false", auto.splitlines())
        # sudoers 폴백 규칙
        sudoers = (doc / "etc/sudoers.d/mungtaengi-updater-check").read_text()
        self.assertIn("NOPASSWD: /usr/lib/mungtaengi-updater/check-updates.sh", sudoers)
        # 업데이트 도우미: 새 의존성까지 설치하는 --with-new-pkgs upgrade
        apply_sh = (doc / "usr/lib/mungtaengi-updater/apply-updates.sh").read_text()
        self.assertIn("--with-new-pkgs", apply_sh)
        self.assertIn("upgrade", apply_sh)
        self.assertIn("apt-get update", apply_sh)
        check_sh = (doc / "usr/lib/mungtaengi-updater/check-updates.sh").read_text()
        self.assertIn("MUNGTAENGI_UPGRADABLE=", check_sh)
        self.assertIn("--with-new-pkgs", check_sh)
        self.assertIn("apt-get update", check_sh)
        # updater 스크립트의 버전 표기와 VERSION 파일 일치
        updater_src = (ROOT / "packages/mungtaengi-updater/files/mungtaengi-updater").read_text()
        self.assertIn(f'__version__ = "{ver}"', updater_src)

    def test_defender_package_contents(self):
        ver = (ROOT / "packages/mungtaengi-defender/VERSION").read_text().strip()
        self.assertEqual(ver, "1.0.0")
        deb = self.dist / "pool/main/m/mungtaengi-defender" / f"mungtaengi-defender_{ver}_all.deb"
        self.assertTrue(deb.is_file(), f"missing {deb}")
        contents = run(["dpkg-deb", "--contents", str(deb)]).stdout
        for needle in ("/usr/bin/mungtaengi-defender", "/usr/bin/mungtaengi-uac",
                       "/usr/lib/mungtaengi-uac/sudo-askpass", "/etc/profile.d/mungtaengi-uac.sh",
                       "/usr/share/applications/mungtaengi-defender.desktop",
                       "/usr/share/icons/hicolor/scalable/apps/mungtaengi-defender.svg",
                       "/usr/share/doc/mungtaengi-defender/README",
                       "/usr/share/doc/mungtaengi-defender/copyright"):
            self.assertIn(needle, contents)
        for exe in ("usr/bin/mungtaengi-defender", "usr/bin/mungtaengi-uac", "usr/lib/mungtaengi-uac/sudo-askpass"):
            line = [l for l in contents.splitlines() if l.rstrip().endswith("/" + exe)][0]
            self.assertTrue(line.startswith("-rwxr-xr-x"), f"{exe} must be executable: {line}")
        depends = run(["dpkg-deb", "--field", str(deb), "Depends"]).stdout.strip()
        self.assertIn("python3-tk", depends)
        self.assertIn("ca-certificates", depends)
        with tempfile.TemporaryDirectory() as td:
            run(["dpkg-deb", "-x", str(deb), td])
            desktop = (Path(td) / "usr/share/applications/mungtaengi-defender.desktop").read_text()
            self.assertIn("Exec=/usr/bin/mungtaengi-defender", desktop)
            self.assertIn("Icon=mungtaengi-defender", desktop)
            svg = (Path(td) / "usr/share/icons/hicolor/scalable/apps/mungtaengi-defender.svg").read_text()
            self.assertIn("<svg", svg)
            # 클로버 + 방패 아이콘 (케인 밈 클로버)
            self.assertIn("rotate(90 32 32)", svg)
            self.assertIn("cloverLeaf", svg)
            for pyf in ("usr/bin/mungtaengi-defender", "usr/bin/mungtaengi-uac"):
                src = (Path(td) / pyf).read_text()
                ast.parse(src)
                self.assertTrue(src.startswith("#!/usr/bin/python3"))
            profile_sh = (Path(td) / "etc/profile.d/mungtaengi-uac.sh").read_text()
            self.assertIn("sudo()", profile_sh)
            self.assertIn("mungtaengi-uac --confirm", profile_sh)
            self.assertIn("SUDO_ASKPASS=/usr/lib/mungtaengi-uac/sudo-askpass", profile_sh)
            for flag in ("-n", "-S", "-l", "-v", "-k", "-K", "-h", "-V", "--help", "--version"):
                self.assertIn(flag, profile_sh)
            askpass = (Path(td) / "usr/lib/mungtaengi-uac/sudo-askpass").read_text()
            self.assertIn("mungtaengi-uac --askpass", askpass)
            readme = (Path(td) / "usr/share/doc/mungtaengi-defender/README").read_text()
            self.assertIn(f"mungtaengi-defender {ver}", readme)
            self.assertIn("mungtaengi-uac", readme)
        with tempfile.TemporaryDirectory() as cd:
            run(["dpkg-deb", "-e", str(deb), cd])
            postinst = (Path(cd) / "postinst").read_text()
            postrm = (Path(cd) / "postrm").read_text()
        self.assertIn("/etc/bash.bashrc", postinst)
        self.assertIn("mungtaengi-uac.sh", postinst)
        self.assertIn("mungtaengi-uac", postrm)

    def test_release_depends_include_wine_and_obs(self):
        ver = (ROOT / "packages/mungtaengi-release/VERSION").read_text().strip()
        deb = self.dist / "pool/main/m/mungtaengi-release" / f"mungtaengi-release_{ver}_all.deb"
        depends = run(["dpkg-deb", "--field", str(deb), "Depends"]).stdout.strip()
        parts = [d.strip() for d in depends.split(",")]
        for needle in ("wine", "obs-studio", "obs-plugins"):
            self.assertIn(needle, parts)
        updater_min = (ROOT / "packages/mungtaengi-release/DEPENDS_MIN_UPDATER").read_text().strip()
        self.assertIn(f"mungtaengi-updater (>= {updater_min})", depends)
        updater_ver = (ROOT / "packages/mungtaengi-updater/VERSION").read_text().strip()
        self.assertGreaterEqual(updater_ver, updater_min, "DEPENDS_MIN_UPDATER 보다 낮은 업데이터 버전은 안 됨")
        defender_min = (ROOT / "packages/mungtaengi-release/DEPENDS_MIN_DEFENDER").read_text().strip()
        self.assertIn(f"mungtaengi-defender (>= {defender_min})", depends)
        defender_ver = (ROOT / "packages/mungtaengi-defender/VERSION").read_text().strip()
        self.assertGreaterEqual(defender_ver, defender_min, "DEPENDS_MIN_DEFENDER 보다 낮은 Defender 버전은 안 됨")
        desc = run(["dpkg-deb", "--field", str(deb), "Description"]).stdout
        self.assertIn("OBS Studio", desc)
        self.assertIn("Wine", desc)
        self.assertIn("Defender", desc)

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
        self.assertEqual(len(manifest["packages"]), 4)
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

    @staticmethod
    def _load_updater():
        path = ROOT / "packages/mungtaengi-updater/files/mungtaengi-updater"
        spec = importlib.util.spec_from_loader(
            "mungtaengi_updater_t", importlib.machinery.SourceFileLoader("mungtaengi_updater_t", str(path)))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_updater_autostart_oobe_wait(self):
        mod = self._load_updater()
        tick = {"t": 0.0}

        def clock():
            tick["t"] += 0.05
            return tick["t"]

        # OOBE 미설치이고 프로세스도 없으면 기다리지 않는다
        self.assertTrue(mod.wait_for_oobe(timeout=5, sleep_fn=lambda s: None, clock=clock,
                                          marker_fn=lambda: False, process_fn=lambda: False,
                                          installed_fn=lambda: False))
        # 완료 표시가 곧 생기면 기다렸다가 True
        calls = {"n": 0}

        def marker_later():
            calls["n"] += 1
            return calls["n"] > 3

        self.assertTrue(mod.wait_for_oobe(timeout=5, sleep_fn=lambda s: None, clock=clock,
                                          marker_fn=marker_later, process_fn=lambda: False,
                                          installed_fn=lambda: True))
        self.assertGreater(calls["n"], 3)
        # OOBE 프로세스가 살아 있으면 (표시가 있어도) 끝날 때까지 기다린다
        proc = {"n": 0}

        def process_until_gone():
            proc["n"] += 1
            return proc["n"] < 3

        self.assertTrue(mod.wait_for_oobe(timeout=5, sleep_fn=lambda s: None, clock=clock,
                                          marker_fn=lambda: True, process_fn=process_until_gone,
                                          installed_fn=lambda: True))
        self.assertGreaterEqual(proc["n"], 3)
        # 끝나지 않으면 최대 대기 타임아웃 후 False 로 빠져나온다
        slow = {"t": 0.0}

        def slow_clock():
            slow["t"] += 0.4
            return slow["t"]

        self.assertFalse(mod.wait_for_oobe(timeout=1.0, sleep_fn=lambda s: None, clock=slow_clock,
                                           marker_fn=lambda: False, process_fn=lambda: False,
                                           installed_fn=lambda: True))
        # 완료 표시 경로: 최신 OOBE 는 ~/.config/mungtaengi-lang, 예전/별칭 mungtaengi-oobe.done 도 인정
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "mungtaengi-lang"
            self.assertFalse(mod.oobe_marker_present([str(p1), str(Path(td) / "mungtaengi-oobe.done")]))
            p1.write_text("ko\n")
            self.assertTrue(mod.oobe_marker_present([str(p1), str(Path(td) / "mungtaengi-oobe.done")]))
            p1.unlink()
            (Path(td) / "mungtaengi-oobe.done").write_text("1\n")
            self.assertTrue(mod.oobe_marker_present([str(p1), str(Path(td) / "mungtaengi-oobe.done")]))

    def test_updater_background_lock_and_pid_detection(self):
        mod = self._load_updater()
        with tempfile.TemporaryDirectory() as td:
            lock_path = os.path.join(td, "autostart.lock")
            first = mod.acquire_lock(lock_path)
            self.assertIsNotNone(first)
            # 중복 실행 방지: 같은 잠금 파일은 두 번째 획득이 거부된다
            self.assertIsNone(mod.acquire_lock(lock_path))
            mod.release_lock(first)
            again = mod.acquire_lock(lock_path)
            self.assertIsNotNone(again)
            mod.release_lock(again)
            # GUI PID 파일 탐지
            pid = "424242"
            proc = Path(td) / "proc"
            (proc / pid).mkdir(parents=True)
            (proc / pid / "cmdline").write_bytes(b"/usr/bin/python3\x00/usr/bin/mungtaengi-updater\x00--gui\x00")
            self.assertTrue(mod.is_mungtaengi_updater_pid(pid, str(proc)))
            self.assertFalse(mod.is_mungtaengi_updater_pid("1", str(proc)))
            pidfile = Path(td) / "gui.pid"
            pidfile.write_text(pid + "\n")
            with mock.patch.object(mod, "pid_alive", return_value=True):
                self.assertTrue(mod.gui_running(str(pidfile), str(proc)))
                pidfile.write_text("999999\n")
                self.assertFalse(mod.gui_running(str(pidfile), str(proc)))

    def test_updater_check_output_and_notification_helpers(self):
        mod = self._load_updater()
        info = mod.parse_check_output(
            "MUNGTAENGI_CHECK_UPDATE=0\nMUNGTAENGI_UPGRADABLE=2\n"
            "MUNGTAENGI_PACKAGE=wine\nMUNGTAENGI_PACKAGE=obs-studio\n")
        self.assertEqual(info["updated"], "0")
        self.assertEqual(info["upgradable"], 2)
        self.assertEqual(info["packages"], ["wine", "obs-studio"])
        self.assertEqual(info["error"], "")
        info_err = mod.parse_check_output(
            "MUNGTAENGI_CHECK_UPDATE=1\nMUNGTAENGI_UPGRADABLE=0\nMUNGTAENGI_CHECK_ERROR=apt-get update 실패\n")
        self.assertEqual(info_err["error"], "apt-get update 실패")
        self.assertEqual(info_err["upgradable"], 0)

        self.assertEqual(mod.notification_summary(1), "업데이트 1개 있음")
        self.assertEqual(mod.notification_summary(3), "업데이트 3개 있음")
        body = mod.notification_body(
            {"packages": ["a", "b", "c", "d", "e", "f", "g"]},
            [{"package": "mungtaengi-release", "kind": "update"}])
        self.assertIn("a, b, c, d, e, f 외 1개", body)
        self.assertIn("뭉탱이 패키지: mungtaengi-release", body)
        self.assertIn("업데이터 열기", body)

        # 헬퍼 명령 후보: pkexec(polkit allow_active=yes) 먼저, sudo -n 폴백 다음
        with mock.patch.object(mod.os.path, "exists", side_effect=lambda p: p == mod.CHECK_HELPER), \
                mock.patch.object(mod.shutil, "which",
                                  side_effect=lambda n: "/usr/bin/" + n if n in ("pkexec", "sudo") else None), \
                mock.patch.object(mod.os, "geteuid", return_value=1000):
            cmds = mod.check_helper_commands()
            self.assertEqual(cmds[0], ["/usr/bin/pkexec", mod.CHECK_HELPER])
            self.assertEqual(cmds[1], ["/usr/bin/sudo", "-n", "--", mod.CHECK_HELPER])

    def test_updater_background_check_gating(self):
        mod = self._load_updater()
        with tempfile.TemporaryDirectory() as td:
            env = {"MUNGTAENGI_BG_LOG": str(Path(td) / "bg.log")}
            with mock.patch.dict(os.environ, env):
                # 업데이트 0개 → 알림 없음
                zero = ({"updated": "0", "upgradable": 0, "packages": [], "error": ""}, "pkexec")
                with mock.patch.object(mod, "run_privileged_check", return_value=zero), \
                        mock.patch.object(mod, "send_notify_send") as ns, \
                        mock.patch.object(mod, "show_update_popup") as popup:
                    res = mod.background_check_once()
                    self.assertTrue(res["ok"])
                    self.assertFalse(res["notified"])
                    ns.assert_not_called()
                    popup.assert_not_called()
                # 업데이트 있음 → notify-send 시도 + Tk 팝업
                some = ({"updated": "0", "upgradable": 2, "packages": ["wine", "obs-studio"], "error": ""}, "pkexec")
                with mock.patch.object(mod, "run_privileged_check", return_value=some), \
                        mock.patch.object(mod, "gui_running", return_value=False), \
                        mock.patch.object(mod, "fetch_repo_state", side_effect=RuntimeError("offline")), \
                        mock.patch.object(mod, "send_notify_send", return_value=True) as ns, \
                        mock.patch.object(mod, "show_update_popup", return_value=True) as popup:
                    res = mod.background_check_once(open_callback=lambda: None)
                    self.assertTrue(res["ok"])
                    self.assertTrue(res["notified"])
                    self.assertEqual(res["upgradable"], 2)
                    ns.assert_called_once()
                    popup.assert_called_once()
                # GUI 가 이미 떠 있으면 알림 생략
                with mock.patch.object(mod, "run_privileged_check", return_value=some), \
                        mock.patch.object(mod, "gui_running", return_value=True), \
                        mock.patch.object(mod, "send_notify_send") as ns, \
                        mock.patch.object(mod, "show_update_popup") as popup:
                    res = mod.background_check_once()
                    self.assertEqual(res.get("reason"), "gui_running")
                    self.assertFalse(res["notified"])
                    ns.assert_not_called()
                    popup.assert_not_called()
                # 헬퍼 실행 실패 → 조용히 실패
                with mock.patch.object(mod, "run_privileged_check", return_value=(None, None)), \
                        mock.patch.object(mod, "send_notify_send") as ns, \
                        mock.patch.object(mod, "show_update_popup") as popup:
                    res = mod.background_check_once()
                    self.assertFalse(res["ok"])
                    ns.assert_not_called()
                    popup.assert_not_called()
                log_text = (Path(td) / "bg.log").read_text()
                self.assertIn("업그레이드 가능 2개", log_text)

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
        expected_debs = len(list((self.dist / "pool/main/m").glob("*/*.deb")))
        self.assertEqual(expected_debs, 4)
        self.assertEqual(len(pkg["added"]) + len(pkg["unchanged"]) + len(pkg["kept_equivalent"]) + len(pkg["replaced"]), expected_debs)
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
