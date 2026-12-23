# 협업 규칙

이 레포는 개인 계정의 private 레포입니다. 개인 레포의 콜라보레이터는 사실상 전원 Write 권한이고,
무료 플랜 private 레포에서는 브랜치 보호(Branch protection)와 Ruleset을 쓸 수 없습니다.
즉 아래 규칙은 **GitHub이 막아주지 않으니 팀 합의로 지킵니다.**

## 절대 규칙 세 줄

1. **`main`에 직접 push 금지.** 무조건 브랜치를 파고 PR로 머지합니다.
2. **`git push --force` 금지.** 히스토리가 날아가면 복구가 어렵습니다.
   본인 브랜치를 정리해야 한다면 `--force-with-lease`를 쓰고, 팀에 먼저 알립니다.
3. **PR 올리기 전에 `main` 을 당겨옵니다.** 뒤처진 채로 올리면 리뷰가
   두 배로 듭니다 (아래 "브랜치가 오래되면").

> 참고: GitHub Education 학생 인증을 받으면 개인 계정에 Pro가 무료로 붙고
> private 레포에서도 브랜치 보호를 켤 수 있습니다. 그 경우 위 규칙을 기술적으로 강제할 수 있습니다.

## 통합할 때 — `docs/to-<이름>.md`

브랜치를 `main` 에 통합하는 사람은, **그 브랜치 주인이 알아야 하는데 모를 수
있는 것**을 `docs/to-<이름>.md` 에 적습니다.

머지 커밋 메시지만으로는 부족합니다. 통합하면서 발견한 문제, 그 사이
`main` 에서 바뀌어 상대 작업에 영향이 가는 것, 답이 필요한 질문 —
이런 건 상대가 찾아보지 않으면 영영 모릅니다.

**결론만 적지 않습니다.** "이게 틀렸다" 가 아니라 **어느 파일 몇 번째 줄이,
어떤 근거로 틀렸고, 어떻게 직접 확인할 수 있는지**까지 씁니다.
통합한 사람도 틀릴 수 있으니 확인 경로를 남겨야 합니다.

문서는 계속 덮어씁니다(누적 로그가 아닙니다). 맨 위에 기준 `main` 커밋과
갱신 날짜를 적어서, 읽는 사람이 "언제 기준 이야기인지" 알 수 있게 합니다.

## 브랜치 이름

| 종류 | 형식 | 예시 |
| --- | --- | --- |
| 기능 개발 | `feature/<설명>` | `feature/lidar-filter` |
| 버그 수정 | `fix/<설명>` | `fix/tf-timestamp` |
| 실험 | `experiment/<설명>` | `experiment/nav2-tuning` |
| 문서 | `docs/<설명>` | `docs/setup-guide` |

이름은 영문 소문자와 하이픈으로 씁니다. 담당자 구분이 필요하면 `feature/<이름>-<설명>` 형태도 괜찮습니다.

## 처음 클론할 때 (인증)

GitHub은 **2021년 8월부터 git 명령에서 계정 비밀번호를 받지 않습니다.**
아래처럼 나오면 비밀번호를 잘못 친 게 아니라 방식이 폐지된 것입니다.

```
remote: Invalid username or token. Password authentication is not supported for Git operations.
```

구글 계정으로 GitHub에 로그인하고 있다면 GitHub 비밀번호 자체가 없을 수도 있습니다.
웹 로그인과 git 인증은 별개입니다.

### Personal Access Token

한 번만 쓰거나 공용 PC에서 작업할 때 씁니다.

1. GitHub → 프로필 → **Settings** → 맨 아래 **Developer settings**
2. **Personal access tokens → Tokens (classic)** → **Generate new token (classic)**
3. 스코프는 **`repo`** 체크, 만료일 설정
4. 생성 직후 나오는 토큰을 복사 (다시 볼 수 없습니다)

실행하는 명령은 이 한 줄뿐입니다.

```bash
git clone https://github.com/jaebeom/ROKEY_P1_B2.git
```

그러면 git이 두 가지를 물어봅니다. **아래는 화면에 나타나는 내용이지 입력할 명령이
아닙니다.** 통째로 붙여넣으면 `Username:: command not found` 가 납니다.

```text
Cloning into 'ROKEY_P1_B2'...
Username for 'https://github.com':          ← jaebeom  (GitHub 아이디, 이메일 아님)
Password for 'https://jaebeom@github.com':  ← 토큰 붙여넣기
```

토큰은 붙여넣어도 화면에 표시되지 않습니다. 정상이니 그대로 Enter를 치세요.

인증에 실패하면 `ROKEY_P1_B2` 폴더가 빈 채로 남아, 다시 시도할 때
`destination path already exists` 가 납니다. 지우고 다시 하세요.

```bash
rm -rf ROKEY_P1_B2
```

### SSH 키

본인 노트북처럼 계속 쓰는 기기에 편합니다. 매번 안 물어봅니다.

```bash
ssh-keygen -t ed25519 -C "본인메일@example.com"     # Enter 세 번
cat ~/.ssh/id_ed25519.pub                          # 출력 전체 복사
```

GitHub → **Settings → SSH and GPG keys → New SSH key** 에 붙여넣은 뒤:

```bash
git clone git@github.com:jaebeom/ROKEY_P1_B2.git
```

### 어느 기기에 무엇을 쓰나

두 기기의 계정 이름이 둘 다 `rokey` 라 헷갈리기 쉽습니다. **누가 접근할 수 있는
기기인지**로 판단하세요.

| 기기 | 성격 | 권장 |
| --- | --- | --- |
| 본인 실습 PC (예: `rokey-550XBE`) | 나만 쓴다 | **SSH 키** — 한 번 등록하면 안 물어봄 |
| 마스터 PC (`MS-05`) | 조원 전체가 SSH로 접속 | **자격증명을 두지 않는다** |

마스터 PC는 여러 명이 같은 계정으로 들어옵니다. 거기에 SSH 키를 만들거나
`credential.helper store` 를 켜면 접속하는 사람 전부가 내 계정으로 push할 수
있게 됩니다. 마스터 PC에서는 `git pull` 만 하고 커밋·push는 본인 기기에서 합니다
([docs/remote-access.md](docs/remote-access.md) 참고).

### SSH 키 등록 확인

```bash
ssh -T git@github.com
```

`Hi <아이디>! You've successfully authenticated` 가 나오면 됩니다.
셸 접근은 안 된다는 문구가 같이 나오는 것이 정상입니다.

`Permission denied (publickey)` 가 나오면 공개키를 GitHub에 아직 등록하지 않은
것입니다. `cat ~/.ssh/id_ed25519.pub` 출력을 등록하세요.

## 작업 흐름

```bash
# 1. 최신 main에서 시작
git switch main
git pull origin main

# 2. 브랜치 생성
git switch -c feature/내작업

# 3. 작업 → 커밋
git add <변경한 파일>
git commit -m "feat: 라이다 노이즈 필터 노드 추가"

# 4. 푸시
git push -u origin feature/내작업

# 5. GitHub에서 PR 생성 → 리뷰 → merge
```

머지된 브랜치는 지웁니다.

```bash
git switch main && git pull origin main
git branch -d feature/내작업
git push origin --delete feature/내작업
```

### 브랜치가 오래되면 `main` 을 당겨옵니다

**PR 을 올리기 전에 얼마나 뒤처졌는지 봅니다.**

```bash
git fetch origin
git rev-list --left-right --count origin/main...HEAD
#        ↑ 뒤처진 수    ↑ 내가 앞선 수
git merge origin/main          # 뒤처졌으면 당겨온다
```

2026-08-25 에 검토한 PR 5건 중 **4건이 40~151커밋 뒤처진 상태**로 올라왔습니다.
그러면 두 가지가 생깁니다.

- **리뷰어가 "이건 이미 고쳐졌다" 를 매번 골라내야 합니다.** 실제로 한 PR 은
  지적 사항의 절반이 이미 해결됐거나 사실과 달랐습니다. 그대로 작업 목록을
  만들었으면 헛일을 했을 겁니다.
- **옛 코드가 되살아납니다.** 특히 여러 사람이 만지는 파일에서, 뒤처진
  브랜치를 병합하면 그 사이 고쳐진 것이 조용히 되돌아갈 수 있습니다.

며칠 가는 브랜치라면 **하루에 한 번쯤** `git merge origin/main` 을 해두면
충돌이 작게 여러 번 나뉘어서 훨씬 쉽습니다. 몰아서 하면 한 번에 크게 납니다.

## 커밋 메시지

```
<타입>: <한 줄 요약>
```

| 타입 | 용도 |
| --- | --- |
| `feat` | 기능 추가 |
| `fix` | 버그 수정 |
| `refactor` | 동작 변경 없는 구조 개선 |
| `docs` | 문서 |
| `chore` | 빌드 설정, 패키지 파일 등 |
| `test` | 테스트 |

- 요약은 50자 안쪽, 무엇을 왜 바꿨는지 알 수 있게 씁니다.
- 한 커밋에 한 가지 변경만 담습니다.

## PR 규칙

- PR은 작게 유지합니다. 파일 수십 개짜리 PR은 아무도 리뷰하지 못합니다.
- 최소 1명 리뷰 후 머지합니다. 리뷰어가 없으면 팀 채널에 링크를 공유하고 하루 기다립니다.
- 본인 PR은 본인이 머지합니다(리뷰 승인 후).
- 머지 전에 로컬에서 빌드가 되는지 확인합니다.

## 커밋하면 안 되는 것

- `build/`, `install/`, `log/` — colcon 산출물. 각자 로컬에서 생성됩니다.
- rosbag(`*.db3`, `rosbag2_*/`), 맵 파일, 대용량 데이터셋 — 레포가 순식간에 수백 MB가 됩니다.
- `.env`, 개인 API 키, 로봇 IP 등 비밀값.

`.gitignore`에 이미 들어 있지만, 실수로 스테이징했다면 커밋 전에 빼세요.

```bash
git restore --staged build install log
```

## `git pull` 이 "Need to specify how to reconcile divergent branches" 라고 멈출 때

에러가 아닙니다. **git 이 합치는 방식을 물어보는 것**입니다.

`git pull` 은 `fetch` + `합치기` 인데, 브랜치가 갈라져 있으면 git 2.27 부터는
방식을 안 정해두면 그냥 멈춥니다. 예전에는 조용히 merge 했는데 의도치 않은
머지 커밋이 생긴다고 해서 바뀌었습니다.

한 번만 설정하면 다시 안 뜹니다.

```bash
git config --global pull.rebase false     # pull 할 때 merge 로 합친다
```

**이 레포는 merge 가 맞습니다.** 아래에 적힌 대로 이미 푸시한 브랜치에서는
rebase 를 쓰지 않기 때문입니다. 여러 명이 같은 브랜치를 만지는 지금 상황에서
rebase 로 pull 하면 남의 커밋 해시가 바뀌어 꼬입니다.

그때그때 넘어가려면 `git pull --no-rebase` 를 쓰면 됩니다.

## 충돌이 났을 때

```bash
git switch feature/내작업
git fetch origin
git merge origin/main     # 충돌 해결 → git add → git commit
git push
```

`git rebase`는 이미 푸시한 브랜치에서는 쓰지 않습니다(히스토리가 바뀌어 남이 꼬입니다).
