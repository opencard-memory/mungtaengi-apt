# packages/ — `.deb` 패키지 소스

`scripts/build-debs.sh` 가 이 디렉터리의 파일을 읽어 `dist/pool/main/m/<패키지>/<패키지>_<버전>_all.deb` 를 만듭니다.

```
packages/
├── mungtaengi-archive-keyring/   공개키 + DEB822 소스 설정 (keys/, web/mungtaengi.sources 를 사용)
│   ├── VERSION                  2026.12.27
│   ├── README.in                설치되는 /usr/share/doc/.../README 템플릿 (@KEY_FPR@)
│   └── postinst
├── mungtaengi-release/           버전 메타 패키지 (/etc/mungtaengi-release)
│   ├── VERSION                  1.1
│   ├── DEPENDS_MIN_KEYRING      2026.12.27  (Depends 하한 — 다른 패키지 버전이 올라도 안 바뀜)
│   ├── DEPENDS_MIN_UPDATER      1.0.0
│   ├── mungtaengi-release.in    @KEY_FPR@
│   └── README.in                @RELEASE_VERSION@
└── mungtaengi-updater/           뭉탱이 업데이터 GUI (Tkinter)
    ├── VERSION                  1.0.1
    ├── README.in                @UPDATER_VERSION@
    ├── postinst
    └── files/
        ├── mungtaengi-updater          → /usr/bin/mungtaengi-updater
        ├── apply-updates.sh            → /usr/lib/mungtaengi-updater/apply-updates.sh
        ├── mungtaengi-updater.desktop  → /usr/share/applications/
        └── mungtaengi-updater.svg      → /usr/share/icons/hicolor/scalable/apps/
```

- `VERSION` 파일은 한 줄(예: `1.0.1`)로 적습니다. `control` 의 `Version`, 의존성, 파일 이름이 모두 이 값을 따릅니다.
- `@PLACEHOLDER@` 는 빌드할 때 `scripts/build-debs.sh` 의 `render()` 가 채웁니다.
- `control`(Package/Version/Depends/Description 등)과 `copyright`, `Installed-Size` 는 `scripts/build-debs.sh` 안에서 생성합니다.
- 패키지마다 들어가는 파일 배치가 다르면 `scripts/build-debs.sh` 의 `build_<패키지>()` 함수를 추가하고 마지막에 호출합니다.

## 업데이트 방법

1. 파일을 수정하고 `VERSION` 을 올린다 (예: `1.0.0` → `1.0.1`). 같은 버전으로 내용만 바꾸면 수신기가 "교체(경고)" 로 처리하니 버전을 올리는 걸 권장합니다.
2. `main` 에 push → GitHub Actions 가 빌드·검증 후 dc01 에 자동 배포합니다.
3. 로컬 확인: `./scripts/build-debs.sh` → `dpkg-deb -I dist/pool/main/m/<패키지>/*.deb`.
