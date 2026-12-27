#!/usr/bin/env bash
# dc01(apt.opencard.uk)로 배포 페이로드를 보내는 스크립트.
# GitHub Actions(deploy-apt.yml)와 로컬 수동 배포에서 같은 스크립트를 쓴다.
#
# 환경변수:
#   DC01_HOST                기본 koreabrawl.duckdns.org
#   DC01_USER                기본 ubuntu
#   DC01_PORT                기본 22
#   DC01_SSH_KEY_FILE        배포 전용 SSH 개인키 경로 (기본 ~/.ssh/dc01_deploy)
#   DC01_KNOWN_HOSTS_FILE    known_hosts 경로 (기본 ~/.ssh/known_hosts)
#
# 사용법: scripts/build-debs.sh && scripts/make-payload.sh && DC01_SSH_KEY_FILE=... scripts/deploy.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PAYLOAD="${1:-${REPO_ROOT}/dist/deploy-payload.tar.gz}"

HOST="${DC01_HOST:-koreabrawl.duckdns.org}"
USER_="${DC01_USER:-ubuntu}"
PORT="${DC01_PORT:-22}"
KEY_FILE="${DC01_SSH_KEY_FILE:-$HOME/.ssh/dc01_deploy}"
KNOWN_HOSTS="${DC01_KNOWN_HOSTS_FILE:-$HOME/.ssh/known_hosts}"

[[ -f "${PAYLOAD}" ]] || { echo "[!] 페이로드 없음: ${PAYLOAD} — scripts/build-debs.sh && scripts/make-payload.sh 먼저 실행" >&2; exit 1; }
[[ -r "${KEY_FILE}" ]] || { echo "[!] 배포 SSH 키를 읽을 수 없음: ${KEY_FILE}" >&2; exit 1; }
[[ -r "${KNOWN_HOSTS}" ]] || { echo "[!] known_hosts 를 읽을 수 없음: ${KNOWN_HOSTS}" >&2; exit 1; }
command -v ssh >/dev/null || { echo "[!] ssh 클라이언트가 필요합니다" >&2; exit 1; }

OUT="$(mktemp)"
trap 'rm -f "${OUT}"' EXIT
echo "[deploy] ${USER_}@${HOST}:${PORT} 로 $(basename "${PAYLOAD}") ($(stat -c%s "${PAYLOAD}") B) 전송"

set +e
ssh -T -p "${PORT}" -i "${KEY_FILE}" \
    -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes \
    -o UserKnownHostsFile="${KNOWN_HOSTS}" -o ConnectTimeout=20 -o ServerAliveInterval=15 \
    "${USER_}@${HOST}" < "${PAYLOAD}" > "${OUT}" 2>&1
RC=$?
set -e

# sudo use_pty 로 \r 이 섞일 수 있어 제거하고 그대로 로그에 남긴다
tr -d '\r' < "${OUT}" > "${OUT}.clean"
cat "${OUT}.clean" >&2

RESULT="$(grep '^MUNGTAENGI_DEPLOY_RESULT ' "${OUT}.clean" | tail -n1 || true)"
rm -f "${OUT}.clean"

if [[ ${RC} -ne 0 ]]; then
    echo "[!] 배포 실패 (ssh rc=${RC})" >&2
    exit "${RC}"
fi
if [[ -z "${RESULT}" ]]; then
    echo "[!] 수신기 결과(MUNGTAENGI_DEPLOY_RESULT)가 없습니다" >&2
    exit 1
fi
if ! printf '%s' "${RESULT}" | grep -q '"ok":true'; then
    echo "[!] 수신기가 실패를 보고했습니다: ${RESULT}" >&2
    exit 1
fi
echo "[deploy] 완료: ${RESULT}"
