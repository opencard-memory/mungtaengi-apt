# keys/ — APT 저장소 공개 GPG 키

`apt.opencard.uk` 의 `dists/stable/InRelease`·`Release.gpg` 를 서명하는 **공개키**입니다.
비밀키는 저장소에 **없으며**, `dc01` 의 `/opt/mungtaengi-apt/gnupg` (root, 0700)에만 있습니다.

| 파일 | 설명 |
|---|---|
| `mungtaengi-archive-keyring.gpg` | 바이너리 공개키링 — `https://apt.opencard.uk/mungtaengi-archive-keyring.gpg` 와 `/usr/share/keyrings/mungtaengi-archive-keyring.gpg` 로 설치됨 |
| `mungtaengi-archive-keyring.asc` | ASCII-armored 공개키 — `/usr/share/keyrings/mungtaengi-archive-keyring.asc` |

- 키: `Mungtaengi Linux Archive Signing Key <apt@opencard.uk>`
- 알고리즘: RSA 4096
- 지문: `18F1 D785 9B5F 2D32 7604 5394 AC11 CBFA 4850 40E0`
  (지문 없이: `18F1D7859B5F2D3276045394AC11CBFA485040E0`)

## 검증

```bash
gpg --show-keys keys/mungtaengi-archive-keyring.asc
gpgv --keyring keys/mungtaengi-archive-keyring.gpg dists/stable/InRelease   # 받은 InRelease 검증
```

## 키 교체(회전) 시

1. `dc01` 의 `/opt/mungtaengi-apt/gnupg` 에 새 비밀키를 만들고 공개키를 이 디렉터리에 내보낸다.
2. `server/mungtaengi-apt-deploy.py` 의 `EXPECTED_FPR` 와 `scripts/make-manifest.py` 의 기본
   `FINGERPRINT`, `scripts/build-debs.sh` 의 `MUNGTAENGI_KEY_FPR` 를 새 지문으로 바꾼다.
3. push 하면 Actions 가 새 공개키를 배포하고 `publish.sh` 가 새 키로 서명한다.
   (고정 지문과 다르면 수신기가 배포를 거부하므로, 지문 변경 커밋과 키 교체가 함께 이뤄져야 한다.)

> ⚠️ 개인키·비밀번호·토큰은 절대 이 디렉터리나 저장소에 커밋하지 않습니다. `scripts/security-scan.sh` 가 CI 에서 막습니다.
