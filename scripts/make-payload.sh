#!/usr/bin/env bash
# 배포 페이로드(deploy-payload.tar.gz) 생성: web · keys · server · debs + manifest.json
# 사용법: scripts/build-debs.sh && scripts/make-payload.sh [출력파일]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
DIST_DIR="${DIST_DIR:-${REPO_ROOT}/dist}"
OUT="${1:-${DIST_DIR}/deploy-payload.tar.gz}"

STAGE="$(mktemp -d)"
trap 'rm -rf "${STAGE}"' EXIT
mkdir -p "${STAGE}/web" "${STAGE}/keys" "${STAGE}/server" "${STAGE}/debs"

for f in index.html style.css app.js favicon.svg robots.txt sitemap.xml install.sh mungtaengi.sources; do
    cp "${REPO_ROOT}/web/${f}" "${STAGE}/web/${f}"
done
cp "${REPO_ROOT}/keys/mungtaengi-archive-keyring.gpg" "${REPO_ROOT}/keys/mungtaengi-archive-keyring.asc" "${STAGE}/keys/"
cp "${REPO_ROOT}/server/publish.sh" "${REPO_ROOT}/server/nginx-apt.opencard.uk.conf" "${STAGE}/server/"

shopt -s nullglob
debs=("${DIST_DIR}"/pool/main/m/*/*.deb)
if [[ ${#debs[@]} -eq 0 ]]; then
    echo "[!] ${DIST_DIR}/pool/main/m 아래에 빌드된 .deb 가 없습니다 — scripts/build-debs.sh 먼저 실행" >&2
    exit 1
fi
cp "${debs[@]}" "${STAGE}/debs/"

python3 "${SCRIPT_DIR}/make-manifest.py" "${STAGE}"

mkdir -p "$(dirname "${OUT}")"
OUT="$(cd "$(dirname "${OUT}")" && pwd)/$(basename "${OUT}")"
# 디렉터리 엔트리 없이 파일만 담는다 (수신기는 일반 파일 멤버만 허용)
( cd "${STAGE}" && tar --sort=name --owner=0 --group=0 --numeric-owner --mtime='UTC 2024-01-01' \
    -czf "${OUT}" manifest.json web/* keys/* server/* debs/* )
echo "[payload] ${OUT} ($(stat -c%s "${OUT}") B, sha256 $(sha256sum "${OUT}" | awk '{print $1}'))"
