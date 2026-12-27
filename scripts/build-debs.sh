#!/usr/bin/env bash
# 뭉탱이 리눅스 APT 저장소(apt.opencard.uk)용 .deb 빌드
#   mungtaengi-archive-keyring · mungtaengi-release · mungtaengi-updater · mungtaengi-defender
#
# 사용법 (root 필요 없음 · dpkg-deb 가 있는 Debian/Ubuntu/CI 러너에서 실행):
#   ./scripts/build-debs.sh
#
# 결과물:
#   dist/pool/main/m/<패키지>/<패키지>_<버전>_all.deb   (APT pool 레이아웃 그대로)
#
# 환경변수:
#   DIST_DIR            출력 루트 (기본: <repo>/dist)
#   KEYRING_VERSION     mungtaengi-archive-keyring 버전 덮어쓰기 (기본: packages/.../VERSION)
#   RELEASE_VERSION     mungtaengi-release 버전 덮어쓰기
#   UPDATER_VERSION     mungtaengi-updater 버전 덮어쓰기
#   DEFENDER_VERSION    mungtaengi-defender 버전 덮어쓰기
#   MUNGTAENGI_KEY_FPR  서명 키 지문 (기본 18F1D7859B5F2D3276045394AC11CBFA485040E0)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PACKAGES_DIR="${REPO_ROOT}/packages"
KEYS_DIR="${REPO_ROOT}/keys"
WEB_DIR="${REPO_ROOT}/web"

MAINTAINER="Mungtaengi Linux Archive <apt@opencard.uk>"
HOMEPAGE="https://apt.opencard.uk/"
KEY_FPR="${MUNGTAENGI_KEY_FPR:-18F1D7859B5F2D3276045394AC11CBFA485040E0}"

key_fpr_spaced() {
    printf '%s' "$1" | sed 's/.\{4\}/& /g; s/ $//'
}

version_of() {
    local pkg="$1" override="$2"
    if [[ -n "${override}" ]]; then
        printf '%s' "${override}"
    else
        tr -d ' \t\r\n' < "${PACKAGES_DIR}/${pkg}/VERSION"
    fi
}

KEYRING_VERSION="$(version_of mungtaengi-archive-keyring "${KEYRING_VERSION:-}")"
RELEASE_VERSION="$(version_of mungtaengi-release "${RELEASE_VERSION:-}")"
UPDATER_VERSION="$(version_of mungtaengi-updater "${UPDATER_VERSION:-}")"
DEFENDER_VERSION="$(version_of mungtaengi-defender "${DEFENDER_VERSION:-}")"
# mungtaengi-release 의 Depends 하한 — 다른 패키지 버전이 올라가도 여기 적힌 하한은 고정이라
# 기존 release 패키지의 control 이 저절로 바뀌지 않는다 (바꾸려면 이 파일들과 RELEASE_VERSION 을 함께 올린다).
RELEASE_DEP_KEYRING_MIN="$(tr -d ' \t\r\n' < "${PACKAGES_DIR}/mungtaengi-release/DEPENDS_MIN_KEYRING")"
RELEASE_DEP_UPDATER_MIN="$(tr -d ' \t\r\n' < "${PACKAGES_DIR}/mungtaengi-release/DEPENDS_MIN_UPDATER")"
RELEASE_DEP_DEFENDER_MIN="$(tr -d ' \t\r\n' < "${PACKAGES_DIR}/mungtaengi-release/DEPENDS_MIN_DEFENDER")"

DIST_DIR="${DIST_DIR:-${REPO_ROOT}/dist}"
POOL_DIR="${DIST_DIR}/pool/main"
BUILD_DIR="${DIST_DIR}/build"

command -v dpkg-deb >/dev/null || { echo "[!] dpkg-deb 가 필요합니다 (apt-get install dpkg)" >&2; exit 1; }
for f in "${KEYS_DIR}/mungtaengi-archive-keyring.gpg" "${KEYS_DIR}/mungtaengi-archive-keyring.asc" \
         "${WEB_DIR}/mungtaengi.sources" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/mungtaengi-updater" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/apply-updates.sh" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/check-updates.sh" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/mungtaengi-updater.desktop" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/mungtaengi-updater-autostart.desktop" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/mungtaengi-updater.svg" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/mungtaengi-updater-check.sudoers" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/uk.opencard.mungtaengi.updater.policy" \
         "${PACKAGES_DIR}/mungtaengi-updater/files/uk.opencard.mungtaengi.updater.check.policy" \
         "${PACKAGES_DIR}/mungtaengi-defender/files/mungtaengi-defender" \
         "${PACKAGES_DIR}/mungtaengi-defender/files/mungtaengi-uac" \
         "${PACKAGES_DIR}/mungtaengi-defender/files/mungtaengi-uac-sudo-askpass" \
         "${PACKAGES_DIR}/mungtaengi-defender/files/mungtaengi-uac.sh" \
         "${PACKAGES_DIR}/mungtaengi-defender/files/mungtaengi-defender.desktop" \
         "${PACKAGES_DIR}/mungtaengi-defender/files/mungtaengi-defender.svg"; do
    [[ -f "${f}" ]] || { echo "[!] 누락: ${f}" >&2; exit 1; }
done

rm -rf "${BUILD_DIR}" "${DIST_DIR}/pool"
mkdir -p "${BUILD_DIR}" "${POOL_DIR}"

# 템플릿의 @PLACEHOLDER@ 치환 (bash 문자열에서 & 와 \ 를 안전하게 이스케이프)
render() {
    local src="$1" dst="$2"; shift 2
    local expr=""
    while [[ $# -gt 0 ]]; do
        local key="$1" val="$2"; shift 2
        local esc="${val//\\/\\\\}"; esc="${esc//&/\\&}"; esc="${esc//|/\\|}"
        if [[ -n "${expr}" ]]; then expr+="; "; fi
        expr+="s|@${key}@|${esc}|g"
    done
    sed -e "${expr}" "${src}" > "${dst}"
}

copyright_text() {
    local pkg="$1"
    cat <<EOF
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: ${pkg}
Upstream-Contact: Mungtaengi Linux Archive <apt@opencard.uk>
Source: ${HOMEPAGE}

Files: *
Copyright: 2026 Mungtaengi Linux Project (이지훈)
License: MIT
 Permission is hereby granted, free of charge, to any person obtaining a copy
 of this software and associated documentation files (the "Software"), to deal
 in the Software without restriction, including without limitation the rights
 to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 copies of the Software, and to permit persons to whom the Software is
 furnished to do so, subject to the following conditions:
 .
 The above copyright notice and this permission notice shall be included in
 all copies or substantial portions of the Software.
 .
 THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 THE SOFTWARE.
EOF
}

installed_size() {
    du -sk --exclude=DEBIAN "$1" | awk '{print $1}'
}

finalize() {
    local staging="$1" outdir="$2" debname="$3"
    mkdir -p "${outdir}"
    chmod 755 "${staging}" "${staging}/DEBIAN"
    chmod 644 "${staging}/DEBIAN/control"
    for s in preinst postinst prerm postrm; do
        [[ -f "${staging}/DEBIAN/${s}" ]] && chmod 755 "${staging}/DEBIAN/${s}"
    done
    dpkg-deb --root-owner-group -Zxz --build "${staging}" "${outdir}/${debname}" >/dev/null
    echo "[deb] ${outdir}/${debname} ($(stat -c%s "${outdir}/${debname}") B)"
}

# ---------------------------------------------------------------------------
# 1) mungtaengi-archive-keyring
# ---------------------------------------------------------------------------
build_keyring() {
    local pkg="mungtaengi-archive-keyring" src="${PACKAGES_DIR}/mungtaengi-archive-keyring"
    local dir="${BUILD_DIR}/${pkg}" outdir="${POOL_DIR}/m/${pkg}"
    mkdir -p "${dir}/DEBIAN" "${dir}/usr/share/keyrings" \
             "${dir}/etc/apt/sources.list.d" \
             "${dir}/usr/share/doc/${pkg}"
    install -m 644 "${KEYS_DIR}/mungtaengi-archive-keyring.gpg" "${dir}/usr/share/keyrings/mungtaengi-archive-keyring.gpg"
    install -m 644 "${KEYS_DIR}/mungtaengi-archive-keyring.asc" "${dir}/usr/share/keyrings/mungtaengi-archive-keyring.asc"
    install -m 644 "${WEB_DIR}/mungtaengi.sources" "${dir}/etc/apt/sources.list.d/mungtaengi.sources"
    copyright_text "${pkg}" > "${dir}/usr/share/doc/${pkg}/copyright"
    render "${src}/README.in" "${dir}/usr/share/doc/${pkg}/README" \
        KEY_FPR "${KEY_FPR}" KEY_FPR_SPACED "$(key_fpr_spaced "${KEY_FPR}")"
    install -m 755 "${src}/postinst" "${dir}/DEBIAN/postinst"
    cat > "${dir}/DEBIAN/control" <<EOF
Package: ${pkg}
Version: ${KEYRING_VERSION}
Architecture: all
Maintainer: ${MAINTAINER}
Installed-Size: $(installed_size "${dir}")
Section: misc
Priority: optional
Homepage: ${HOMEPAGE}
Description: Mungtaengi Linux APT archive signing key and repository config
 뭉탱이 리눅스 공식 APT 저장소(https://apt.opencard.uk)의 GPG 서명 공개키와
 DEB822 소스 설정(/etc/apt/sources.list.d/mungtaengi.sources)을 설치합니다.
 .
 키: Mungtaengi Linux Archive Signing Key <apt@opencard.uk>
 지문: ${KEY_FPR}
EOF
    finalize "${dir}" "${outdir}" "${pkg}_${KEYRING_VERSION}_all.deb"
}

# ---------------------------------------------------------------------------
# 2) mungtaengi-release (버전 메타 패키지)
# ---------------------------------------------------------------------------
build_release() {
    local pkg="mungtaengi-release" src="${PACKAGES_DIR}/mungtaengi-release"
    local dir="${BUILD_DIR}/${pkg}" outdir="${POOL_DIR}/m/${pkg}"
    mkdir -p "${dir}/DEBIAN" "${dir}/etc" "${dir}/usr/share/doc/${pkg}"
    render "${src}/mungtaengi-release.in" "${dir}/etc/mungtaengi-release" KEY_FPR "${KEY_FPR}"
    copyright_text "${pkg}" > "${dir}/usr/share/doc/${pkg}/copyright"
    render "${src}/README.in" "${dir}/usr/share/doc/${pkg}/README" RELEASE_VERSION "${RELEASE_VERSION}"
    cat > "${dir}/DEBIAN/control" <<EOF
Package: ${pkg}
Version: ${RELEASE_VERSION}
Architecture: all
Maintainer: ${MAINTAINER}
Installed-Size: $(installed_size "${dir}")
Section: metapackages
Priority: optional
Homepage: ${HOMEPAGE}
Depends: mungtaengi-archive-keyring (>= ${RELEASE_DEP_KEYRING_MIN}), mungtaengi-updater (>= ${RELEASE_DEP_UPDATER_MIN}), mungtaengi-defender (>= ${RELEASE_DEP_DEFENDER_MIN}), wine, obs-studio, obs-plugins
Description: Mungtaengi Linux release metapackage
 뭉탱이 리눅스 릴리즈 메타 패키지입니다. 버전 정보(/etc/mungtaengi-release)를
 설치하고 공식 APT 저장소 키링·뭉탱이 업데이터·뭉탱이 Defender(보안 센터 + mungtaengi-uac)를 함께 설치합니다.
 Wine(Windows 앱 호환)과 OBS Studio(화면 녹화·방송)도 기본으로 함께 설치합니다.
 .
  VERSION="1.0 (Yuringesung)" · Suite=stable · https://apt.opencard.uk
EOF
    finalize "${dir}" "${outdir}" "${pkg}_${RELEASE_VERSION}_all.deb"
}

# ---------------------------------------------------------------------------
# 3) mungtaengi-updater (케인 밈 컨셉 GUI 업데이터)
# ---------------------------------------------------------------------------
build_updater() {
    local pkg="mungtaengi-updater" src="${PACKAGES_DIR}/mungtaengi-updater"
    local dir="${BUILD_DIR}/${pkg}" outdir="${POOL_DIR}/m/${pkg}"
    mkdir -p "${dir}/DEBIAN" "${dir}/usr/bin" "${dir}/usr/lib/mungtaengi-updater" \
             "${dir}/usr/share/applications" \
             "${dir}/usr/share/icons/hicolor/scalable/apps" \
             "${dir}/usr/share/polkit-1/actions" \
             "${dir}/etc/xdg/autostart" "${dir}/etc/sudoers.d" \
             "${dir}/usr/share/doc/${pkg}"
    install -m 755 "${src}/files/mungtaengi-updater" "${dir}/usr/bin/mungtaengi-updater"
    install -m 755 "${src}/files/apply-updates.sh" "${dir}/usr/lib/mungtaengi-updater/apply-updates.sh"
    install -m 755 "${src}/files/check-updates.sh" "${dir}/usr/lib/mungtaengi-updater/check-updates.sh"
    install -m 644 "${src}/files/mungtaengi-updater.desktop" "${dir}/usr/share/applications/mungtaengi-updater.desktop"
    install -m 644 "${src}/files/mungtaengi-updater-autostart.desktop" "${dir}/etc/xdg/autostart/mungtaengi-updater-autostart.desktop"
    install -m 644 "${src}/files/mungtaengi-updater.svg" "${dir}/usr/share/icons/hicolor/scalable/apps/mungtaengi-updater.svg"
    install -m 644 "${src}/files/uk.opencard.mungtaengi.updater.policy" "${dir}/usr/share/polkit-1/actions/uk.opencard.mungtaengi.updater.policy"
    install -m 644 "${src}/files/uk.opencard.mungtaengi.updater.check.policy" "${dir}/usr/share/polkit-1/actions/uk.opencard.mungtaengi.updater.check.policy"
    install -m 440 "${src}/files/mungtaengi-updater-check.sudoers" "${dir}/etc/sudoers.d/mungtaengi-updater-check"
    copyright_text "${pkg}" > "${dir}/usr/share/doc/${pkg}/copyright"
    render "${src}/README.in" "${dir}/usr/share/doc/${pkg}/README" UPDATER_VERSION "${UPDATER_VERSION}"
    install -m 755 "${src}/postinst" "${dir}/DEBIAN/postinst"
    cp "${dir}/DEBIAN/postinst" "${dir}/DEBIAN/postrm"
    cat > "${dir}/DEBIAN/control" <<EOF
Package: ${pkg}
Version: ${UPDATER_VERSION}
Architecture: all
Maintainer: ${MAINTAINER}
Installed-Size: $(installed_size "${dir}")
Section: admin
Priority: optional
Homepage: ${HOMEPAGE}
Depends: python3 (>= 3.9), python3-tk, apt, pkexec | policykit-1
Recommends: polkitd, mate-polkit | lxpolkit, sudo
Description: Mungtaengi Updater — 뭉탱이 리눅스 공식 업데이트 GUI
 케인 밈 컨셉의 뭉탱이 리눅스 업데이트 관리자입니다.
 apt.opencard.uk 저장소의 패키지 변경사항을 확인하고, polkit(pkexec) 또는
 Tkinter 비밀번호 창 + sudo로 apt-get update && apt-get --with-new-pkgs upgrade 를
 실행하며 진행 로그를 보여 줍니다.
 .
  · 앱 메뉴 > 시스템 > 뭉탱이 업데이터
  · 로그인 시 자동 시작(/etc/xdg/autostart): OOBE(초기 설정)가 끝나면 창을 한 번
    띄우고, 이후 1시간마다 백그라운드에서 비밀번호 없이 업데이트를 확인해
    업데이트가 있으면 [나중에]/[업데이터 열기] 알림창을 띄웁니다
    (polkit uk.opencard.mungtaengi.updater.check allow_active=yes · sudoers NOPASSWD 폴백)
  · polkit 정책(uk.opencard.mungtaengi.updater.policy) 포함 — XFCE에 별도
    인증 에이전트가 없으면 설치된 에이전트를 자동으로 띄우고, 안 되면
    비밀번호 입력 창으로 안전하게 sudo를 사용합니다.
  · Python3 + Tkinter(데비안 XFCE 기본 의존성) · 추가 런타임 의존성 없음
EOF
    finalize "${dir}" "${outdir}" "${pkg}_${UPDATER_VERSION}_all.deb"
}

# ---------------------------------------------------------------------------
# 4) mungtaengi-defender (보안 센터 GUI/CLI) + mungtaengi-uac (사용자 계정 컨트롤 스타일)
# ---------------------------------------------------------------------------
build_defender() {
    local pkg="mungtaengi-defender" src="${PACKAGES_DIR}/mungtaengi-defender"
    local dir="${BUILD_DIR}/${pkg}" outdir="${POOL_DIR}/m/${pkg}"
    mkdir -p "${dir}/DEBIAN" "${dir}/usr/bin" "${dir}/usr/lib/mungtaengi-uac" \
             "${dir}/etc/profile.d" "${dir}/usr/share/applications" \
             "${dir}/usr/share/icons/hicolor/scalable/apps" \
             "${dir}/usr/share/doc/${pkg}"
    install -m 755 "${src}/files/mungtaengi-defender" "${dir}/usr/bin/mungtaengi-defender"
    install -m 755 "${src}/files/mungtaengi-uac" "${dir}/usr/bin/mungtaengi-uac"
    install -m 755 "${src}/files/mungtaengi-uac-sudo-askpass" "${dir}/usr/lib/mungtaengi-uac/sudo-askpass"
    install -m 644 "${src}/files/mungtaengi-uac.sh" "${dir}/etc/profile.d/mungtaengi-uac.sh"
    install -m 644 "${src}/files/mungtaengi-defender.desktop" "${dir}/usr/share/applications/mungtaengi-defender.desktop"
    install -m 644 "${src}/files/mungtaengi-defender.svg" "${dir}/usr/share/icons/hicolor/scalable/apps/mungtaengi-defender.svg"
    copyright_text "${pkg}" > "${dir}/usr/share/doc/${pkg}/copyright"
    render "${src}/README.in" "${dir}/usr/share/doc/${pkg}/README" DEFENDER_VERSION "${DEFENDER_VERSION}"
    install -m 755 "${src}/postinst" "${dir}/DEBIAN/postinst"
    install -m 755 "${src}/postrm" "${dir}/DEBIAN/postrm"
    cat > "${dir}/DEBIAN/control" <<EOF
Package: ${pkg}
Version: ${DEFENDER_VERSION}
Architecture: all
Maintainer: ${MAINTAINER}
Installed-Size: $(installed_size "${dir}")
Section: admin
Priority: optional
Homepage: ${HOMEPAGE}
Depends: python3 (>= 3.10), python3-tk, ca-certificates
Recommends: fonts-nanum | fonts-noto-cjk
Suggests: sudo
Description: Mungtaengi Defender — 뭉탱이 리눅스 보안 센터 (바이러스 및 위협 방지) + mungtaengi-uac
 Windows 보안(Windows Defender) 스타일의 뭉탱이 리눅스 보안 앱입니다.
 · 홈: "조치가 필요하지 않습니다" / "조치 필요" 상태 카드 · 마지막 검사 · 정의 버전
 · 검사: 빠른 검사 · 전체 검사 · 폴더/파일 지정 · 시스템 영역(관리자, UAC)
 · 정의 업데이트: https://defender.opencard.uk/api/v1/signatures (EICAR + 오픈소스 악성 해시 피드)
 · 클라우드 기반 보호(해시 평판 조회) · 자동 샘플 제출(해시·위협명만) · 실시간 감시
 · 제외(폴더/확장자) · 격리소(zlib 압축 격리/복원/영구 삭제) · 경고 배너 + 팝업([격리]/[제거]/[허용])
 · mungtaengi-uac: Windows 사용자 계정 컨트롤 스타일 동의 창(--cmd/--confirm/--askpass)
   + /etc/profile.d/mungtaengi-uac.sh 로 데스크톱 터미널의 일반 sudo <명령> 에 UAC 창을 띄웁니다
   (sudo -n·-S·-l·-v·-k·-h·--help·--version 등 비대화형·조회 호출과 SSH/비GUI TTY 는 그대로 통과).
 · 아이콘: 케인 밈 클로버 + 보안 방패 (Icon=mungtaengi-defender)
 · Python3 + Tkinter 외 추가 런타임 의존성 없음
EOF
    finalize "${dir}" "${outdir}" "${pkg}_${DEFENDER_VERSION}_all.deb"
}

build_keyring
build_updater
build_defender
build_release

echo "[done] .deb 4종 빌드 완료 → ${POOL_DIR}"
find "${POOL_DIR}" -name '*.deb' -printf '  %p\n' | sort
