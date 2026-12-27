#!/usr/bin/env bash
# 배포 후 https://apt.opencard.uk 라이브 상태를 검증한다.
#   - 랜딩 페이지·install.sh·공개키·InRelease/Release/Release.gpg 응답
#   - InRelease(클리어사인) / Release.gpg(분리 서명) gpgv 검증
#   - 방금 빌드한 .deb 가 Packages 인덱스에 올바른 SHA256/Filename 으로 있고 실제로 내려받아지는지
#   - deploy-info.json 의 commit 이 이번 실행 커밋과 같은지 (GITHUB_SHA 가 있을 때)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
DIST_DIR="${DIST_DIR:-${REPO_ROOT}/dist}"
BASE="${APT_BASE_URL:-https://apt.opencard.uk}"
BASE="${BASE%/}"
CB="hc=${GITHUB_RUN_ID:-local}-$(date +%s)"
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

command -v curl >/dev/null || { echo "[!] curl 필요" >&2; exit 1; }
command -v gpgv >/dev/null || { echo "[!] gpgv 필요 (apt-get install -y gpgv)" >&2; exit 1; }

fetch() { curl -fsS --retry 5 --retry-delay 3 --retry-all-errors --max-time 40 "$1" -o "$2"; }
url() { printf '%s/%s' "${BASE}" "$1"; }

echo "[health] 1/6 랜딩·설치 스크립트 확인"
fetch "$(url "?${CB}")" "${TMP}/index.html"
grep -q '뭉탱이' "${TMP}/index.html"
grep -q 'apt.opencard.uk/install.sh' "${TMP}/index.html"
fetch "$(url "install.sh?${CB}")" "${TMP}/install.sh"
grep -q 'apt.opencard.uk' "${TMP}/install.sh"
cmp -s "${TMP}/install.sh" "${REPO_ROOT}/web/install.sh" || echo "[health] 참고: 라이브 install.sh 가 저장소와 다릅니다(CDN 캐시 가능)"
fetch "$(url "mungtaengi.sources?${CB}")" "${TMP}/mungtaengi.sources"
cmp -s "${TMP}/mungtaengi.sources" "${REPO_ROOT}/web/mungtaengi.sources" || { echo "[!] 라이브 mungtaengi.sources 불일치" >&2; exit 1; }
fetch "$(url "mungtaengi-archive-keyring.gpg?${CB}")" "${TMP}/keyring.gpg"
cmp -s "${TMP}/keyring.gpg" "${REPO_ROOT}/keys/mungtaengi-archive-keyring.gpg" || { echo "[!] 라이브 공개키 불일치" >&2; exit 1; }

echo "[health] 2/6 APT 메타데이터 + 서명 검증"
fetch "$(url "dists/stable/InRelease?${CB}")" "${TMP}/InRelease"
fetch "$(url "dists/stable/Release?${CB}")" "${TMP}/Release"
fetch "$(url "dists/stable/Release.gpg?${CB}")" "${TMP}/Release.gpg"
gpgv --keyring "${REPO_ROOT}/keys/mungtaengi-archive-keyring.gpg" "${TMP}/InRelease"
gpgv --keyring "${REPO_ROOT}/keys/mungtaengi-archive-keyring.gpg" "${TMP}/Release.gpg" "${TMP}/Release"
fetch "$(url "dists/stable/main/binary-amd64/Packages.gz?${CB}")" "${TMP}/Packages.gz"
gunzip -c "${TMP}/Packages.gz" > "${TMP}/Packages"
grep -q '^Suite: stable$' "${TMP}/Release"
grep -q '^Codename: stable$' "${TMP}/Release"

echo "[health] 3/6 빌드한 패키지가 인덱스에 있는지"
shopt -s nullglob
debs=("${DIST_DIR}"/pool/main/m/*/*.deb)
[[ ${#debs[@]} -gt 0 ]] || { echo "[!] 빌드된 .deb 없음" >&2; exit 1; }
for d in "${debs[@]}"; do
    fn="$(basename "${d}")"
    name="$(dpkg-deb --field "${d}" Package)"
    ver="$(dpkg-deb --field "${d}" Version)"
    arch="$(dpkg-deb --field "${d}" Architecture)"
    sha="$(sha256sum "${d}" | awk '{print $1}')"
    rel="pool/main/${name:0:1}/${name}/${fn}"
    # 같은 버전이 내용 동일(재빌드)이면 기존 파일이 유지될 수 있으므로 name+version+filename 만 필수 확인
    awk -v name="${name}" -v ver="${ver}" -v arch="${arch}" -v fn="${fn}" -v rel="${rel}" '
        BEGIN { RS=""; found=0 }
        {
            if ($0 ~ ("(^|\n)Package: " name "\n") && $0 ~ ("(^|\n)Version: " ver "\n") &&
                $0 ~ ("(^|\n)Architecture: " arch "\n") && $0 ~ ("(^|\n)Filename: " rel "\n")) found=1
        }
        END { exit(found ? 0 : 1) }' "${TMP}/Packages" || { echo "[!] Packages 에 없음: ${rel}" >&2; exit 1; }
    # 인덱스의 SHA256 이 이번 빌드와 같거나, 같지 않으면 라이브 .deb 해시와 같은지 확인(재빌드 유지 케이스)
    idx_sha="$(awk -v rel="${rel}" 'BEGIN{RS=""; ORS="\n"} $0 ~ ("(^|\n)Filename: " rel "\n") { if (match($0, /\nSHA256: [0-9a-f]+/)) print substr($0, RSTART+9, RLENGTH-9) }' "${TMP}/Packages" | head -n1 | tr -d '\n')"
    if [[ "${idx_sha}" != "${sha}" ]]; then
        fetch "$(url "${rel}?${CB}")" "${TMP}/live.deb"
        live_sha="$(sha256sum "${TMP}/live.deb" | awk '{print $1}')"
        [[ "${live_sha}" == "${idx_sha}" ]] || { echo "[!] ${rel}: 인덱스 해시(${idx_sha:0:12})와 실제 파일(${live_sha:0:12}) 불일치" >&2; exit 1; }
        echo "[health]   ${fn}: 재빌드 동일 내용으로 기존 파일 유지 (${idx_sha:0:12}…)"
    else
        fetch "$(url "${rel}?${CB}")" "${TMP}/live.deb"
        live_sha="$(sha256sum "${TMP}/live.deb" | awk '{print $1}')"
        [[ "${live_sha}" == "${sha}" ]] || { echo "[!] ${rel}: 다운로드 해시 불일치" >&2; exit 1; }
        echo "[health]   ${fn}: 인덱스·다운로드 해시 일치 (${sha:0:12}…)"
    fi
done

echo "[health] 4/6 apt 시뮬레이션 (격리된 상태에서 apt-get update)"
if command -v apt-get >/dev/null && [[ "$(id -u)" -eq 0 ]]; then
    APT="$(mktemp -d)"
    mkdir -p "${APT}/lists/partial" "${APT}/parts"
    # 격리 테스트 동안만 Signed-By 경로를 저장소의 공개키 파일로 바꾼 사본을 쓴다
    sed "s|/usr/share/keyrings/mungtaengi-archive-keyring.gpg|${REPO_ROOT}/keys/mungtaengi-archive-keyring.gpg|" \
        "${REPO_ROOT}/web/mungtaengi.sources" > "${APT}/parts/mungtaengi.sources"
    : > "${APT}/sources.list"
    apt-get update \
        -o "Dir::Etc::sourcelist=${APT}/sources.list" \
        -o "Dir::Etc::sourceparts=${APT}/parts" \
        -o "Dir::State::lists=${APT}/lists" \
        -o "Dir::State::status=/dev/null" \
        -o "Dir::Cache=${APT}/cache" \
        -o "APT::Architecture=amd64" \
        -o "Acquire::Languages=none" \
        -o "APT::Get::List-Cleanup=0" >/dev/null
    apt-cache \
        -o "Dir::Etc::sourcelist=${APT}/sources.list" \
        -o "Dir::Etc::sourceparts=${APT}/parts" \
        -o "Dir::State::lists=${APT}/lists" \
        -o "Dir::State::status=/dev/null" \
        -o "Dir::Cache=${APT}/cache" \
        -o "APT::Architecture=amd64" \
        policy mungtaengi-updater | grep -q 'https://apt.opencard.uk stable/main amd64 Packages'
    echo "[health]   apt-get update OK (https://apt.opencard.uk stable InRelease 검증됨)"
    rm -rf "${APT}"
else
    echo "[health] 4/6 apt 시뮬레이션 건너뜀 (root 아님 또는 apt-get 없음)"
fi

echo "[health] 5/6 deploy-info.json 확인"
fetch "$(url "deploy-info.json?${CB}")" "${TMP}/deploy-info.json"
python3 - "${TMP}/deploy-info.json" "${GITHUB_SHA:-}" <<'PY'
import json, sys
info = json.load(open(sys.argv[1]))
sha = sys.argv[2]
assert info.get("commit"), "commit missing"
assert info.get("repository") == "opencard-memory/mungtaengi-apt"
if sha:
    assert info["commit"] == sha, f"deploy-info commit {info['commit']} != {sha}"
print(f"[health]   live commit {info['commit'][:10]} · deployed_at {info.get('deployed_at')} · run {info.get('run_id')}")
PY

echo "[health] 6/6 통과 — https://apt.opencard.uk 정상"
echo "HEALTHCHECK_OK"
