#!/usr/bin/env bash
# 저장소에 비밀 정보(개인키·토큰·비밀번호)가 들어가지 않았는지 검사한다.
# GitHub Actions 배포 전 게이트로도 실행된다.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

fail=0

if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    FILES="$(git ls-files)"
else
    FILES="$(find . -type f -not -path './.git/*' -not -path './dist/*' | sed 's|^\./||' | sort)"
fi

# 1) 금지 파일명
BAD_NAMES="$(printf '%s\n' "${FILES}" | grep -E '(^|/)(gnupg|deploy_key|secrets)/|\.(key|pem|p12|pfx)$|(^|/)id_(rsa|ed25519|ecdsa)$|(^|/)\.env$' || true)"
if [[ -n "${BAD_NAMES}" ]]; then
    echo "[!] 비밀 파일 의심:" >&2
    printf '%s\n' "${BAD_NAMES}" >&2
    fail=1
fi

# 2) 내용 패턴 (개인키 블록, GitHub/Cloudflare/AWS 토큰)
PAT='-----BEGIN ([A-Z0-9 ]+ )?PRIVATE KEY-----|-----BEGIN PGP PRIVATE KEY BLOCK-----|gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{20,}|CLOUDFLARE_API_TOKEN=|CF_API_TOKEN=|AKIA[0-9A-Z]{16}'
HITS="$(printf '%s\n' "${FILES}" | while IFS= read -r f; do
    [[ -n "${f}" && -f "${f}" ]] || continue
    case "${f}" in
        *.png|*.jpg|*.jpeg|*.gif|*.iso|*.deb|*.gz|*.gpg) continue ;;
    esac
    grep -nEI "${PAT}" "${f}" 2>/dev/null | sed "s|^|${f}:|" || true
done)"
if [[ -n "${HITS}" ]]; then
    echo "[!] 비밀 패턴 발견:" >&2
    printf '%s\n' "${HITS}" >&2
    fail=1
fi

# 3) keys/ 의 GPG 파일은 공개키만 포함해야 한다
if command -v gpg >/dev/null 2>&1; then
    for k in keys/mungtaengi-archive-keyring.gpg keys/mungtaengi-archive-keyring.asc; do
        if gpg --batch --with-colons --show-keys "${k}" 2>/dev/null | grep -q '^sec'; then
            echo "[!] ${k} 에 GPG 비밀키가 들어 있습니다" >&2
            fail=1
        fi
    done
fi
if ! grep -q '^-----BEGIN PGP PUBLIC KEY BLOCK-----$' keys/mungtaengi-archive-keyring.asc; then
    echo "[!] keys/mungtaengi-archive-keyring.asc 가 공개키 블록이 아닙니다" >&2
    fail=1
fi

[[ ${fail} -eq 0 ]] || exit 1
echo "PASS security-scan: 비밀키/토큰 0건 (파일 $(printf '%s\n' "${FILES}" | grep -c . || true)개 검사)"
