# 한 레포를 여러 세션이 쓸 때 — 워크트리

**이 문서 하나만 읽고 따라 하면 됩니다.** 명령은 §3 에 있습니다.

- 마지막 갱신: 2026-08-25

---

## 1. 무슨 일이 났나

2026-08-25 하루에 **네 번** 났습니다.

| 증상 | 무슨 일이었나 |
| --- | --- |
| 작업하던 파일이 갑자기 다른 내용이 됨 | 남이 `git switch` 를 해서 발밑이 바뀜 |
| 내 커밋에 남의 미완성 코드가 섞임 | `git add -A` 가 쓸어담음. 되감아야 했음 |
| 로컬 `main` 이 내가 안 만든 커밋을 물고 있음 | 다른 세션이 거기에 커밋함 |
| 마스터 PC 가 병합 충돌로 멈춤 | 배포용 폴더에서 브랜치를 갈아끼움 |

원인은 하나입니다.

> **git 브랜치는 폴더 단위입니다.**
> 폴더 하나를 둘이 쓰면, 한쪽의 `git switch` 가 **다른 쪽 파일을 통째로
> 바꿉니다.** 서로 알 방법이 없습니다.

사람이 조심해서 될 문제가 아닙니다. 두 사람이 각자 자기 일을 정상적으로
하는데도 납니다.

---

## 2. 워크트리가 뭔가

`.git` 하나를 공유하면서 **작업 폴더만 나누는 것**입니다.

```
~/ROKEY_P1_B2/.git                          ← 저장소 실체 (하나뿐)
   ├─ ~/ROKEY_P1_B2/                        ← 본체.      main 체크아웃
   ├─ ~/ROKEY_P1_B2/.claude/worktrees/web/  ← 워크트리 A. work/web
   └─ ~/ROKEY_P1_B2/.claude/worktrees/node/ ← 워크트리 B. work/node
```

워크트리 안의 `.git` 은 폴더가 아니라 **한 줄짜리 파일**입니다.

```
gitdir: /home/rokey/ROKEY_P1_B2/.git/worktrees/web
```

즉 커밋·브랜치·오브젝트는 전부 공유하고 **체크아웃된 파일만 따로** 갖습니다.
클론을 새로 뜨는 것과 다릅니다 — 서로의 브랜치가 즉시 보이고, 원격을 거치지
않고 로컬에서 오갈 수 있습니다.

### 제일 중요한 것 — git 이 직접 막아줍니다

```
$ git checkout work/web          # 본체에서 시도
fatal: 'work/web' is already used by worktree at '.../worktrees/web'
```

**같은 브랜치를 두 워크트리에 걸 수 없습니다.** 규칙으로 지키는 게 아니라
도구가 거부합니다. 그래서 두 세션이 동시에 `main` 에 앉는 상황 **자체가**
생기지 않습니다.

---

## 3. 옮기는 법 — 네 줄

```bash
cd ~/ROKEY_P1_B2                 # ← 이거 먼저. 다른 폴더에서 하면 엉뚱한 데 생긴다
git fetch origin
git worktree add -b work/내이름 .claude/worktrees/내이름 origin/main

# 파이썬 가상환경은 본체 것을 링크한다 (142MB 를 또 만들 이유가 없다)
ln -s ~/ROKEY_P1_B2/backend/.venv .claude/worktrees/내이름/backend/.venv

cd .claude/worktrees/내이름      # 이제부터 여기서 작업
```

`-b work/내이름` 이 새 브랜치를 만들고, `origin/main` 이 출발점입니다.

`backend/.env` 를 쓰고 있다면 같이 복사하세요.

```bash
cp ~/ROKEY_P1_B2/backend/.env .claude/worktrees/내이름/backend/.env 2>/dev/null
```

ROS 패키지를 빌드해야 하면 워크트리 안에서 한 번 돌립니다.

```bash
cd ws_cobot1 && colcon build --symlink-install
```

### 미커밋 작업이 있다면 먼저 챙기세요

지금 작업 중인 게 있으면 **옮기기 전에** 커밋하거나 브랜치에 담아두세요.
워크트리를 만들어도 기존 폴더의 미커밋 변경이 따라오지는 않습니다.

```bash
git switch -c work/내이름-wip     # 임시 브랜치에 담고
git add <파일들>                  # -A 말고 파일 지정
git commit -m "wip: 작업 중"
```

---

## 4. 무엇이 공유되고 무엇이 따로인가

| | 공유 | 따로 |
| --- | :---: | :---: |
| 커밋·브랜치·태그·오브젝트 | ✅ | |
| 원격 설정 (`origin`) | ✅ | |
| **체크아웃된 파일** | | ✅ |
| **현재 브랜치** | | ✅ |
| `backend/.venv` | 링크하면 ✅ | 기본은 따로 |
| `ws_cobot1/build`·`install` | | ✅ |
| `backend/.env` (gitignore) | | ✅ (복사 필요) |
| `backend/data/*.sqlite3` | | ✅ |

디스크는 워크트리당 **60MB 남짓**입니다(venv 링크 제외).

---

## 5. 워크트리에서 `main` 으로 올리기

워크트리는 **`main` 을 체크아웃할 수 없습니다.** 본체가 갖고 있으니까요.
그래서 push 방법이 다릅니다.

```bash
git fetch origin && git merge origin/main    # 최신 위로 올려놓고
git push origin HEAD:main                    # 내 브랜치 → origin 의 main
```

`HEAD:main` 이 "지금 브랜치를 origin 의 main 으로 밀어라" 입니다.
fast-forward 면 그대로 들어갑니다.

> 팀 규칙상 `main` 직접 push 는 금지입니다
> ([CONTRIBUTING.md](../CONTRIBUTING.md)). 위 방법은 **통합 담당이 지시받아
> 올릴 때** 쓰는 것이고, 평소에는 브랜치를 push 하고 PR 을 올립니다.
>
> ```bash
> git push -u origin work/내이름
> ```

본체를 최신으로 맞추려면:

```bash
git -C ~/ROKEY_P1_B2 fetch origin
git -C ~/ROKEY_P1_B2 merge --ff-only origin/main
```

---

## 6. 밟기 쉬운 함정 세 개

실제로 다 밟았습니다.

### ① 엉뚱한 레포에 만들어진다

에이전트 도구로 만들면 **그 세션의 기본 디렉터리** 기준으로 생깁니다.
`cd ~/ROKEY_P1_B2` 를 먼저 하고 `git worktree add` 를 직접 쓰세요.

만들고 나서 확인:

```bash
git worktree list      # 경로가 ROKEY_P1_B2 밑인지
```

### ② `.venv` 링크가 무시되지 않는다 (해결됨)

`.gitignore` 의 `.venv/` 는 **뒤 슬래시 때문에 디렉터리만** 매치합니다.
심볼릭 링크는 안 걸려서 미추적으로 새어나옵니다.

`.venv` (슬래시 없이)로 이미 고쳐뒀으니 지금은 그냥 됩니다. 다시 슬래시를
붙이지 마세요.

### ③ 워크트리 폴더를 `rm -rf` 로 지우면 등록이 남는다

```bash
git worktree remove .claude/worktrees/내이름    # 이렇게 지운다
git worktree prune                              # 이미 지웠으면 정리
```

---

## 7. 마스터 PC 는 해당 없습니다 — 반대 처방입니다

워크트리는 **개발 기기 이야기**입니다. 마스터 PC(MS-05)는 계속
`~/ROKEY_P1_B2` 에서 `main` 만 pull 하는 배포 전용이어야 합니다.

거기는 이걸 걸어두세요.

```bash
git config pull.ff only     # 로컬에 뭔가 생겨 갈라지면 pull 이 그냥 거부한다
```

조용히 병합해서 충돌 상태로 빠지는 대신, "여기 로컬 변경이 있다" 를 즉시
알려줍니다. 2026-08-25 에 마스터 PC 가 `feature/lwh` 로 갈아타 있다가 병합
충돌로 멈춘 일이 있었습니다. **그 상태로 웹을 띄우면 backend 가 통째로
옛날 것**이 됩니다 ([team-workflow.md](team-workflow.md) §4).

---

## 8. 워크트리를 써도 지킬 것 세 줄

도구가 브랜치 충돌은 막아주지만 나머지는 여전히 사람 몫입니다.

- **`git add -A` 대신 파일을 지정**합니다. `-A` 는 남이 편집 중인 파일까지
  쓸어담습니다 (실제로 그렇게 사고가 났습니다)
- **커밋 전에 `git branch --show-current`** 를 봅니다
- **푸시 전에 테스트 종료코드를 확인**합니다. `pytest | tail` 은 종료코드를
  가려서, 실패한 채로 푸시한 적이 있습니다

```bash
python -m pytest -q > /tmp/t.txt 2>&1; echo $?   # 0 이 아니면 푸시 금지
```

---

## 9. 다른 세션에 전할 말 (복사해서 쓰세요)

> 같은 레포 폴더를 여러 세션이 쓰다가 서로 브랜치를 바꿔치우는 사고가
> 하루에 네 번 났습니다. 각자 워크트리로 옮겨주세요.
>
> ```bash
> cd ~/ROKEY_P1_B2
> git fetch origin
> git worktree add -b work/<이름> .claude/worktrees/<이름> origin/main
> ln -s ~/ROKEY_P1_B2/backend/.venv .claude/worktrees/<이름>/backend/.venv
> cd .claude/worktrees/<이름>
> ```
>
> 지금 미커밋 작업이 있으면 **옮기기 전에** 브랜치에 담아두세요.
> 자세한 것은 `docs/worktree-setup.md`.
