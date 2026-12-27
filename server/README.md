# server/ — dc01 서버 설정·퍼블리시·배포 수신기

| 파일 | dc01 설치 위치 | 설명 |
|---|---|---|
| `nginx-apt.opencard.uk.conf` | `/etc/nginx/sites-available/apt.opencard.uk` | `apt.opencard.uk` nginx 가상호스트 (127.0.0.1:8089, Cloudflare Tunnel 뒤). 뭉탱이 저장소·랜딩 + 공식 Debian `trixie`/`trixie-security` 중계(`/debian/`, `/debian-security/`) 포함 |
| `publish.sh` | `/opt/mungtaengi-apt/publish.sh` | `pool/` 스캔 → `apt-ftparchive` 로 `dists/stable/...` 인덱스 → `gpg` 로 `InRelease`·`Release.gpg` 서명 → `gpgv` 자체 검증. `APT_ROOT`·`MUNGTAENGI_GNUPGHOME`·`MUNGTAENGI_KEY_ID` 환경변수를 지원 (어드민 브로커가 임시 저장소에서 실행할 때 사용) |
| `mungtaengi-apt-deploy.py` | `/usr/local/sbin/mungtaengi-apt-deploy` (root, 0755) | 배포 수신기. 페이로드(tar.gz) 검증 → 웹·공개키·publish.sh·pool 병합 → 원자적 `dists` 교체 → nginx 설정 반영 → `deploy-info.json` 갱신 |
| `mungtaengi-apt-deploy-recv` | `/usr/local/sbin/mungtaengi-apt-deploy-recv` (root, 0755) | SSH forced-command 진입점(ubuntu 권한). stdin 페이로드를 임시 파일에 받아 `sudo -n /usr/local/sbin/mungtaengi-apt-deploy <파일>` 실행 |

## dc01 에서 바뀌지 않고 유지되는 것

- GPG **비밀키**: `/opt/mungtaengi-apt/gnupg` (root 0700). 배포 페이로드에는 절대 넣지 않는다.
- **어드민 게시분**(`opencard.uk/admin` → `뭉탱이 APT` 탭): `/api/admin/apt*` 가 업로드·서명 게시하며
  `pool/` 의 기존 `.deb` 를 유지한다. 이 저장소의 배포도 `pool/` 을 병합만 하고 삭제하지 않는다.
  두 경로 모두 같은 잠금 파일 `/run/lock/mungtaengi-admin-publish.lock` 을 사용한다.
- `/var/lib/opencard-apt-stage`, `mungtaengi-apt-publish.socket`, `/usr/local/sbin/mungtaengi-admin-*`
  (어드민 퍼블리시 브로커), `cloudflared` 설정, nginx 다른 사이트, Classic-Brawl.
- 루트 `/srv/mungtaengi-apt` 밖의 `dists/` 스왑은 `renameat2(RENAME_EXCHANGE)` 로 원자적으로 이뤄진다.
  이전 `dists/`·바뀐 파일은 `/var/backups/mungtaengi-apt-deploy/<시각>-<커밋>/` 에 30개까지 보관된다.

## 배포 SSH 키 (제한된 전용 키)

`ubuntu` 의 `/home/ubuntu/.ssh/authorized_keys` 에 아래 한 줄이 등록되어 있다(강제 명령·포워딩 금지).

```
restrict,command="/usr/local/sbin/mungtaengi-apt-deploy-recv" ssh-ed25519 AAAA… github-actions:mungtaengi-apt-deploy
```

- 이 키로는 로그인 셸을 얻을 수 없고, 오직 배포 수신기만 실행된다.
- 개인키는 GitHub Actions Secrets `DC01_SSH_KEY` 에만 있고 저장소에는 없다.
- 키를 거두려면 `authorized_keys` 에서 그 줄을 지우고 `DC01_SSH_KEY` 시크릿을 교체하면 된다.

## 수동 퍼블리시 / 수동 배포

```bash
# dc01 에서: .deb 를 pool/ 에 넣고 한 번
sudo /opt/mungtaengi-apt/publish.sh

# 로컬에서: GitHub Actions 와 같은 경로로 수동 배포
./scripts/build-debs.sh && ./scripts/make-payload.sh
DC01_SSH_KEY_FILE=./deploy_key/dc01_deploy DC01_KNOWN_HOSTS_FILE=./dc01_known_hosts ./scripts/deploy.sh
```

## 참고: dc01 의 nginx·cloudflared (저장소 밖 인프라)

- nginx: `/etc/nginx/sites-available/apt.opencard.uk` → `127.0.0.1:8089` (이 저장소가 동기화)
- cloudflared: `/etc/cloudflared/config.yml` 의 `apt.opencard.uk → http://127.0.0.1:8089`
- Cloudflare DNS: `CNAME apt.opencard.uk → d7b76792-455c-42eb-8f0b-9f9020216296.cfargotunnel.com` (proxied)
- 서명 키 지문: `18F1D7859B5F2D3276045394AC11CBFA485040E0`
