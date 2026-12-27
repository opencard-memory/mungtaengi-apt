# 뭉탱이 리눅스 APT 저장소 (`apt.opencard.uk`)

뭉탱이 리눅스 공식 Debian APT 저장소의 **관리 저장소**입니다.
랜딩 페이지·설치 스크립트·패키지 소스(`.deb`)·공개 GPG 키·`publish.sh`·nginx 설정·GitHub Actions 자동 배포가
여기 한 곳에 있습니다.

- 🌐 라이브: **https://apt.opencard.uk**
- 🖥 서버: `dc01` (`ubuntu@koreabrawl.duckdns.org`, Oracle Cloud 무료 VM) — Cloudflare Tunnel → nginx `127.0.0.1:8089` → `/srv/mungtaengi-apt`
- 🔑 서명 키: `Mungtaengi Linux Archive Signing Key <apt@opencard.uk>` · RSA 4096 · 지문 `18F1 D785 9B5F 2D32 7604 5394 AC11 CBFA 4850 40E0`
- 📦 게시 패키지: `mungtaengi-archive-keyring`, `mungtaengi-release`, `mungtaengi-updater`, `mungtaengi-defender` (자세한 내용은 아래 표)

> 🧩 이 저장소는 원래 `opencard-memory/mungtangei-linux` 의 `web/`·`packaging/`·`assets/apt/` 에 흩어져 있던 APT 저장소 관리를 분리한 것입니다.
> `mungtangei-linux` 에는 ISO 빌드 오버레이(`assets/apt/`)와 ISO 빌드 워크플로만 남아 있습니다.
> `opencard.uk/admin` 의 **뭉탱이 APT** 탭(어드민 업로드·게시, `/api/admin/apt*`)도 같은 `pool/`·`dists/` 를 쓰며, 이 저장소의 배포는 기존 어드민 게시분을 **삭제하지 않고 병합**합니다.

## 저장소 구조

```
.
├── .github/workflows/deploy-apt.yml   GitHub Actions: 빌드 → 검증 → dc01 배포 → 헬스체크
├── keys/                              공개 GPG 키 (mungtaengi-archive-keyring.gpg / .asc)
├── packages/                          .deb 패키지 소스 (VERSION · 파일 · README.in · postinst)
│   ├── mungtaengi-archive-keyring/
│   ├── mungtaengi-defender/
│   ├── mungtaengi-release/
│   └── mungtaengi-updater/
├── web/                               https://apt.opencard.uk/ 랜딩 + 설치 파일
│   ├── index.html  style.css  app.js  favicon.svg  robots.txt  sitemap.xml
│   ├── install.sh                     한 줄 설치 스크립트 (sudo sh -c "$(curl -fsSL https://apt.opencard.uk/install.sh)")
│   └── mungtaengi.sources             DEB822 소스 파일 (Signed-By 지정)
├── scripts/
│   ├── build-debs.sh                  .deb 빌드 → dist/pool/main/m/...
│   ├── make-payload.sh                배포 페이로드(deploy-payload.tar.gz) 생성
│   ├── make-manifest.py               페이로드 manifest.json 생성
│   ├── deploy.sh                      dc01 로 페이로드 전송 (GitHub Actions·수동 공용)
│   ├── healthcheck.sh                 https://apt.opencard.uk 라이브 검증
│   └── security-scan.sh               비밀키·토큰 유출 검사 (CI 게이트)
├── server/                            dc01 서버 설정·퍼블리시·배포 수신기  (server/README.md)
│   ├── nginx-apt.opencard.uk.conf
│   ├── publish.sh
│   ├── mungtaengi-apt-deploy.py
│   └── mungtaengi-apt-deploy-recv
└── tests/                             로컬 테스트 (빌드·페이로드·보안 스캔)
```

## 패키지

| 패키지 | 버전 | 설명 |
|---|---|---|
| `mungtaengi-archive-keyring` | `2026.12.27` | 저장소 GPG 공개키(`/usr/share/keyrings/mungtaengi-archive-keyring.gpg(.asc)`)와 DEB822 소스(`/etc/apt/sources.list.d/mungtaengi.sources`) |
| `mungtaengi-release` | `1.3` | 뭉탱이 리눅스 1.0 (Yuringesung) 버전 메타 패키지 (`/etc/mungtaengi-release`), 키링·업데이터·**뭉탱이 Defender**·**Wine**·**OBS Studio**(obs-plugins 포함) 의존 |
| `mungtaengi-updater` | `1.0.3` | 케인 밈 컨셉 업데이트 GUI (`시스템 > 뭉탱이 업데이터`). 로그인 자동 시작(OOBE 대기 후 창 1회) · 1시간마다 백그라운드 업데이트 확인 알림(무인증 polkit/sudoers) · `pkexec` 로 `apt-get update && apt-get --with-new-pkgs upgrade` |
| `mungtaengi-defender` | `1.0.0` | Windows 보안 스타일 보안 센터(`mungtaengi-defender`) + Windows UAC 스타일 사용자 계정 컨트롤(`mungtaengi-uac` · `--cmd/--confirm/--askpass` · `/etc/profile.d/mungtaengi-uac.sh` sudo 래퍼). 빠른/전체/지정/시스템 검사 · 정의 업데이트(`defender.opencard.uk`) · 클라우드 해시 평판 조회 · 실시간 감시 · 격리소 · 제외 · 경고 배너/팝업 · 클로버 방패 아이콘 |

설치:

```bash
sudo sh -c "$(curl -fsSL https://apt.opencard.uk/install.sh)"
```

## 자주 하는 작업

### 1) 기존 패키지 업데이트

1. `packages/<패키지>/` 의 파일을 수정한다. 예: `packages/mungtaengi-updater/files/mungtaengi-updater`
2. `packages/<패키지>/VERSION` 을 올린다 (예: `1.0.2` → `1.0.3`).
   - `mungtaengi-release` 의 Depends 하한은 `packages/mungtaengi-release/DEPENDS_MIN_KEYRING`·`DEPENDS_MIN_UPDATER` 에 고정되어 있어서, 다른 패키지 버전만 올려도 release 패키지 control 이 저절로 바뀌지 않는다. 하한을 올릴 때는 `RELEASE_VERSION` 도 같이 올린다.
   - 버전을 그대로 두고 내용만 바꾸면 수신기가 경고를 남기고 같은 파일을 **교체**합니다. 배포된 `.deb` 는 nginx·CDN 캐시가 길어서 **버전을 올리는 것을 권장**합니다.
3. `main` 에 push (또는 Actions 탭에서 `Deploy APT repository` → Run workflow).
4. Actions 가 `.deb` 빌드·검증 → dc01 동기화 → `publish.sh` 로 인덱스·서명 갱신 → 헬스체크까지 자동으로 끝냅니다.

> ℹ️ `mungtaengi-release` 1.2 부터 `Depends` 에 `wine`, `obs-studio`, `obs-plugins` 가 들어갑니다.
> 이전 업데이터(≤ 1.0.2)는 `apply-updates.sh` 가 `apt-get upgrade` 만 썼기 때문에 첫 실행에서 업데이터만 1.0.3 으로 올라가고 `mungtaengi-release` 1.2 는 kept back 될 수 있습니다.
> 한 번 더 업데이트를 실행하면(이제 1.0.3 의 `--with-new-pkgs upgrade`) Wine·OBS Studio 까지 설치됩니다.

### 2) 새 패키지 추가

1. `packages/<새패키지>/` 디렉터리를 만들고 `VERSION`, 설치할 파일, `README.in`(선택), `postinst`(선택) 을 둔다.
2. `scripts/build-debs.sh` 에 `build_<새패키지>()` 함수를 추가하고 마지막 호출 목록에 넣는다. (패키지 이름은 `mungtaengi-` 로 시작해야 수신기가 받습니다. `Architecture: all` 또는 `amd64`.)
3. 로컬에서 `./scripts/build-debs.sh && dpkg-deb -I dist/pool/main/m/<새패키지>/*.deb` 로 확인한다.
4. push 하면 자동 배포된다. 기존 `pool/` 의 다른 `.deb`(어드민 게시분 포함)는 그대로 유지된다.

### 3) 웹 랜딩·`install.sh`·소스 파일 수정

`web/` 의 파일을 고치고 push 하면 `https://apt.opencard.uk/` 에 반영됩니다.
(브라우저 캐시가 남지 않도록 nginx 가 `no-cache` 를 보냅니다. `app.js` 를 고치면 `index.html` 의 `app.js?v=...` 도 올려 주세요.)

### 4) nginx 설정 변경

`server/nginx-apt.opencard.uk.conf` 를 고치고 push 하면 dc01 `/etc/nginx/sites-available/apt.opencard.uk` 에 반영됩니다.
수신기가 `nginx -t` 를 먼저 돌리고, 통과할 때만 `systemctl reload nginx` 합니다. 실패하면 자동으로 되돌립니다.

### 5) `publish.sh` 변경

`server/publish.sh` 를 고치고 push 하면 `/opt/mungtaengi-apt/publish.sh` 로 동기화됩니다.
같은 스크립트를 `opencard.uk/admin` 의 어드민 퍼블리시 브로커도 쓰므로, `APT_ROOT`·`MUNGTAENGI_GNUPGHOME`·`MUNGTAENGI_KEY_ID` 환경변수 동작을 깨지 마세요.

## 자동 배포 흐름

`.github/workflows/deploy-apt.yml` — `main` push 또는 `workflow_dispatch`:

1. **보안 스캔** (`scripts/security-scan.sh`) — 개인키·토큰 패턴이 있으면 즉시 실패
2. **빌드** (`scripts/build-debs.sh`) — `dist/pool/main/m/<패키지>/<패키지>_<버전>_<아키텍처>.deb`, `dpkg-deb --info/--contents` 로 검증
3. **테스트** (`python3 -m unittest discover -s tests`)
4. **페이로드 생성** (`scripts/make-payload.sh`) — `web/`·`keys/`·`server/`·`debs/` + `manifest.json`(해시·커밋·실행 ID)
5. **수신기 dry-run** — dc01 상태와 비교만 (반영 없음)
6. **dc01 배포** (`scripts/deploy.sh`) — 전용 SSH 키(제한된 forced command)로 페이로드 전송
   - dc01 `/usr/local/sbin/mungtaengi-apt-deploy-recv` → `sudo -n /usr/local/sbin/mungtaengi-apt-deploy <파일>`
   - 페이로드 경로·해시·GPG 지문(`18F1…40E0` 고정)·`dpkg-deb` 메타데이터 검증
   - 바뀐 웹 파일·공개키·`publish.sh` 동기화 (이전 파일은 `/var/backups/mungtaengi-apt-deploy/` 에 백업)
   - `.deb` 는 `pool/` 에 **병합**(기존 파일 삭제 없음). 새/교체 패키지가 있을 때만 임시 저장소에서 `publish.sh` 로 인덱스·서명을 만들고 `gpgv` 검증 후 `dists/` 를 원자적 교체
   - nginx 설정은 `nginx -t` 통과 시에만 반영·reload
   - `/srv/mungtaengi-apt/deploy-info.json` 에 커밋·실행 ID·시각 기록
7. **헬스체크** (`scripts/healthcheck.sh`) — `https://apt.opencard.uk/` 랜딩·`install.sh`·공개키·`InRelease`/`Release.gpg` 서명(`gpgv`)·`Packages` 인덱스의 `.deb` 해시·실제 다운로드·`deploy-info.json` 커밋 일치·격리된 `apt-get update`

### 필요한 GitHub Actions Secrets

| 이름 | 값 |
|---|---|
| `DC01_HOST` | `koreabrawl.duckdns.org` |
| `DC01_USER` | `ubuntu` |
| `DC01_SSH_KEY` | 배포 전용 ed25519 개인키 (forced command 로만 동작) |
| `DC01_KNOWN_HOSTS` | dc01 의 ed25519 호스트 키 한 줄 |

> 비밀값은 저장소에 절대 커밋하지 않습니다. 공개키는 `keys/`, dc01 호스트 공개키는 위 `DC01_KNOWN_HOSTS` 시크릿에만 있습니다.

### 로컬에서 수동 배포

```bash
./scripts/build-debs.sh
./scripts/make-payload.sh
# 배포 전 비교만: python3 server/mungtaengi-apt-deploy.py --dry-run dist/deploy-payload.tar.gz   (dc01 에서)
DC01_SSH_KEY_FILE=/path/to/dc01_deploy DC01_KNOWN_HOSTS_FILE=/path/to/known_hosts ./scripts/deploy.sh
sudo -E bash scripts/healthcheck.sh    # (curl·gpgv·apt-get 이 있는 호스트)
```

## 보안 원칙

- **비밀키는 저장소에 없다**: GPG 서명 비밀키는 `dc01:/opt/mungtaengi-apt/gnupg` (root 0700), SSH 배포 개인키는 GitHub Actions Secrets 에만 있다.
- **키 교체**: 공개키 지문은 `server/mungtaengi-apt-deploy.py` 의 `EXPECTED_FPR` 과 `keys/README.md` 에 고정되어 있다. 자세한 절차는 [`keys/README.md`](keys/README.md).
- **수신기는 거부 우선**: 허용 목록에 없는 파일, 경로 탈출(`..`), 심볼릭 링크, 지문이 다른 공개키, 메타데이터가 맞지 않는 `.deb`, `nginx -t` 실패는 모두 거부한다.
- `scripts/security-scan.sh` 가 CI 에서 개인키 블록·GitHub/Cloudflare/AWS 토큰 패턴을 검사한다.

## 관련 저장소

- [`opencard-memory/mungtangei-linux`](https://github.com/opencard-memory/mungtangei-linux) — 뭉탱이 리눅스 ISO 빌드(이 저장소 패키지의 `assets/apt/` 오버레이 포함)
- [`opencard-memory/opencardhomepage`](https://github.com/opencard-memory/opencardhomepage) — `opencard.uk/admin` (뭉탱이 APT 탭, `/api/admin/apt*`)
