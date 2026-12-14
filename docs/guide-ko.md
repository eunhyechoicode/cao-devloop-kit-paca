# CAO devloop 키트 안내서

**Jira Story 하나를 맡기면 AI 팀이 sub-task로 나눠 구현합니다. sub-task마다 두 번 리뷰하고, PR을 빌드 · 테스트하고, 최종 리뷰를 거친 뒤 GitHub 자동 머지까지 진행합니다.** 사람은 Story를 승인하고, 사람만 할 수 있는 일을 맡고, 멈췄을 때 답합니다.

이 문서는 설치부터 운영, 알려진 문제, 시험 결과까지 한곳에 모은 한국어 안내서입니다. 영어 문서는 같은 내용을 주제별로 나눠 둔 것입니다([README](../README.md), [github-app.md](github-app.md), [jira.md](jira.md), [doc-tasks.md](doc-tasks.md), [test-run.md](test-run.md), [compared-with-super-agent.md](compared-with-super-agent.md)).

## 1. 레포

| 레포 | 주소 | 내용 |
|---|---|---|
| 키트 | https://github.com/jedikim/cao-devloop-kit | 에이전트 프로필 · 지침 · 스크립트 · 감시 · 테스트 · 문서 |
| 시험 레포 | https://github.com/jedikim/cao-devloop-testbed | 전체 흐름을 실제로 돌려 본 Node.js 포인트 지갑 예제(PR #2 · #3 · #4, `doc-tasks/`) |
| CAO 원본 | https://github.com/awslabs/cli-agent-orchestrator | 에이전트 실행 · 메시지 전달 기반, 참고한 예제 `examples/super-agent` |

## 2. 구성

### 2.1 팀과 모델

| 역할 | 모델 | 하는 일 |
|---|---|---|
| 지휘자 (conductor) | Claude Fable 5.2 (`claude-fable-5-2`) | 사용자와 대화하는 유일한 창구. Jira Story · sub-task 작성, 작업 배분, 기록, PR 최종 리뷰, 머지 판단 실행 |
| 개발 (developer) | Claude Opus 5.5 (`claude-opus-5-5`) | 모든 코딩과 수정, PR 열기, 작업 기록의 "What changed" 작성 |
| 1차 리뷰 (task_reviewer) | Claude Sonnet 5.5 (`claude-sonnet-5-5`) | sub-task마다 첫 리뷰 |
| Codex 리뷰 (codex_reviewer) | GPT-6.3-Astra (`gpt-6.3-astra`, 추론 high) | sub-task마다 두 번째 리뷰, PR을 받아 빌드 · 테스트, 의견 요청에 답 |

네 명은 CAO 세션 하나(`cao-devloop`)에 **한 번만** 띄우고 계속 다시 씁니다. 키트는 에이전트를 스스로 새로 만들거나 지우지 않습니다. 모델은 `workplace.json`의 `team`에서 바꿉니다.

### 2.2 GitHub 신원 두 개

GitHub는 PR 작성자가 자기 PR을 승인하지 못하게 합니다. 그래서 계정 하나로는 "승인 1건" 규칙을 채울 수 없습니다. 키트는 두 번째 계정을 만드는 대신 GitHub App을 씁니다.

| 신원 | 쓰는 쪽 | 하는 일 |
|---|---|---|
| 내 계정 (`gh` CLI) | 개발 에이전트, 머지 판단 | 브랜치 푸시, PR 열기, 자동 머지 걸기 |
| GitHub App (`<앱 이름>[bot]`) | 두 리뷰어, 지휘자, 감시 | task 리뷰 상태 표시, `codex/build-test` · `fable/final-review` 검사 결과, 최종 승인 · 변경 요청, 리뷰 기록 댓글, 사용자 알림 이슈 |

### 2.3 흐름

![구성도](architecture.svg)

```
사용자 ─▶ 지휘자: Story (Jira의 AI Ready Story 키, 또는 대화로 준 Story)
 1  Jira: Story와 sub-task 2~5개 (AI 작업은 라벨 ai, 사람 작업은 라벨 human)
 2  sub-task마다 순서대로
      AI 작업:  개발 → 1차 리뷰 → Codex 2차 리뷰 → 둘 다 같은 커밋에서 PASS → Done
                 FAIL이면 개발이 고치고 1차 리뷰부터 다시
      사람 작업: Story를 Needs Human으로 두고 사람이 끝낼 때까지 기다림
 3  개발이 PR을 열고 작업 기록(doc-tasks/)을 커밋
 4  Codex가 PR을 받아 빌드 · 테스트 → FAIL이면 개발이 고치고 다시
 5  지휘자 최종 리뷰 (App 이름으로 승인 또는 변경 요청)
 6  머지 판단 스크립트가 ARM → GitHub 자동 머지
 7  감시가 머지를 알림 → Jira Done, 기록 닫기
```

모든 sub-task는 1차 리뷰와 Codex 2차 리뷰를 **같은 커밋에서** 통과해야 Done이 됩니다. 스크립트(`story.py`)가 이를 강제합니다. 리뷰 뒤에 커밋이 바뀌면 그 판정은 무효(STALE)가 됩니다.

## 3. 준비물

| 항목 | 내용 | 시험한 버전 |
|---|---|---|
| CAO 서버 | 2.6 이상, GitHub `main` 소스로 설치 | 2.6.0 (`main`, 커밋 `6673446`) |
| Claude Code | 지휘자 · 개발 · 1차 리뷰 | 2.1.346 |
| Codex CLI | Codex 리뷰 | 0.177.4 |
| `gh` | 레포 소유자 계정으로 로그인 | — |
| Python 3.10 이상 | 키트 스크립트(표준 라이브러리만 씀) | 3.12 |
| `openssl`, `tmux`, `git` | App 서명, 감시 실행, 클론 | — |
| Node.js | 시험 레포 빌드 · 테스트 | 24 |
| GitHub App | 4.2절 | — |
| Jira Cloud | 선택. Atlassian Rovo MCP로 접근 | — |

**CAO를 `main` 소스로 설치하는 이유:** PyPI 2.5.5와 GitHub 릴리스 v2.6.0에는 Codex 0.174 이후의 입력 칸을 인식하는 수정(awslabs/cli-agent-orchestrator PR #1600)이 없습니다. 그래서 한 번 답한 Codex 터미널이 계속 "처리 중"으로 보이고, 이후 메시지가 전달되지 않습니다. 웹 화면 묶음이 저장소에 없으므로 소스에서 직접 빌드합니다.

## 4. 설치

### 4.1 CAO 서버

```sh
git clone https://github.com/awslabs/cli-agent-orchestrator ~/work/cao-src
cd ~/work/cao-src/web && npm install && npm run build     # 웹 화면 빌드
uv tool install ~/work/cao-src --reinstall                # cao, cao-server, cao-mcp-server 설치
```

- 갱신할 때: `git pull` → 다시 빌드 → `uv tool install … --reinstall` → 서버 재시작. `cao update`는 이 설치 방식에서 쓰지 않습니다.
- 서버는 systemd 서비스로 띄웁니다. 토큰 인증을 켜려면 환경 변수 `CAO_AUTH_LOCAL_TOKEN`을 서비스 환경 파일에 넣습니다. 이 값은 출력하지 않습니다.

```ini
[Service]
Environment=PATH=<홈>/.local/bin:/usr/local/bin:/usr/bin:/bin
EnvironmentFile=<홈>/.config/cao/local.env        # CAO_AUTH_LOCAL_TOKEN=...
ExecStart=<홈>/.local/bin/cao-server --host <서버 주소> --port 9889
Restart=always
```

- ssh로 명령을 돌릴 때는 `~/.local/bin`이 PATH에 없을 수 있습니다. `bash -lc '…'`나 전체 경로로 실행합니다.

### 4.2 GitHub App

**만들기:** 프로필 사진 → Settings → Developer settings → GitHub Apps → New GitHub App

| 칸 | 값 |
|---|---|
| GitHub App name | 아무 이름(봇 이름은 `<이름>[bot]`이 됨) |
| Homepage URL | 아무 주소(레포 주소도 됨) |
| Webhook → Active | **끔**(감시가 직접 읽어 오므로 받을 주소가 필요 없음) |
| 설치 범위 | Only on this account |

**권한(Repository permissions):**

| 권한 | 수준 | 쓰는 곳 | 없으면 |
|---|---|---|---|
| Checks | Read and write | `codex/build-test`, `fable/final-review` 검사 | 검사 결과를 못 올림(403) |
| Commit statuses | Read and write | `devloop/review-1`, `devloop/review-2` | task 리뷰 표시를 못 올림(403) |
| Contents | **Read and write** | App의 승인을 GitHub가 필수 승인으로 세게 함(App으로 푸시하지는 않음) | 승인은 보이지만 `REVIEW_REQUIRED`로 머지가 막힘 |
| Issues | Read and write | 리뷰 기록 댓글, 사용자 알림 | 기록 · 알림 없음 |
| Pull requests | Read and write | 최종 승인 · 변경 요청 | 최종 리뷰를 못 올림(403) |
| Metadata | Read-only | GitHub 필수 | — |

나머지 권한과 Account permissions는 모두 No access로 둡니다.

**키와 설치:**
1. App 설정 화면에서 App ID를 적어 둡니다(비밀 아님).
2. Credentials → Key pairs → New key로 개인 키(`.pem`)를 받습니다. 화면이 예전 형태면 Private keys → Generate a private key입니다. 이 파일은 App의 비밀번호이므로 레포 · 대화 · 문서에 넣지 않습니다.
3. App 설정 화면 → Install App → 계정 옆 Install → Only select repositories → 대상 레포 → Install.

**권한을 나중에 바꿀 때:** 바꾼 권한은 설치한 계정이 승인해야 적용됩니다. GitHub가 메일을 보내며, 메일이나 Settings → Applications → Installed GitHub Apps → Configure에서 승인합니다. 적용된 뒤에도 이미 자동 머지를 걸어 둔 PR은 열린 채 남을 수 있습니다(10절 3번).

### 4.3 대상 레포

1. CI 작업 이름을 정합니다(시험 레포는 `test`).
2. `AGENTS.md`에 에이전트 규칙을 적고, `CLAUDE.md`에는 `@AGENTS.md` 한 줄을 둡니다. 시험 레포의 [AGENTS.md](https://github.com/jedikim/cao-devloop-testbed/blob/main/AGENTS.md)를 본보기로 씁니다. Story 하나 = 브랜치 `story/<KEY>-<slug>` 하나 = PR 하나, 커밋은 sub-task 키로 시작, 강제 푸시 · rebase · amend 금지, 머지 금지, 작업 기록 규칙.
3. 보호 규칙과 자동 머지를 켭니다(공개 레포, 또는 비공개면 GitHub Pro 이상 필요).

```sh
gh api -X PUT repos/<owner>/<repo>/branches/main/protection --input - <<'JSON'
{
  "required_status_checks": { "strict": false, "contexts": ["test", "codex/build-test", "fable/final-review"] },
  "enforce_admins": true,
  "required_pull_request_reviews": { "dismiss_stale_reviews": true, "required_approving_review_count": 1 },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
gh repo edit <owner>/<repo> --enable-auto-merge --enable-squash-merge --delete-branch-on-merge
```

- `dismiss_stale_reviews`: 새 커밋이 올라오면 승인을 다시 받아야 하므로, 승인은 항상 판단한 그 커밋의 것입니다.
- `enforce_admins`: 소유자도 PR 없이 `main`에 넣지 못합니다.

### 4.4 Jira

**프로젝트:** 팀 관리형(team-managed) 소프트웨어 프로젝트, 칸반 보드. Atlassian MCP는 설정을 읽을 수만 있고 프로젝트 · 상태 · 워크플로를 만들지 못합니다. 그래서 프로젝트를 만들 때 한 번은 사람이 Jira 화면에서 설정합니다(5분 정도).

1. 왼쪽 메뉴 → **Spaces** → **+**(Create space) → **Kanban** → **Use template**.
2. 이름을 적고 **Team-managed**를 고른 뒤 키를 정합니다(시험 레포는 `CDL`). **Next**.
3. "Let's set up your space" 화면에서 **Statuses**를 엽니다. To Do · In Progress · Done은 두고, **Add status**로 AI Ready · AI In Progress · AI Review · Needs Human을 더한 뒤 7절 순서대로 끌어 놓습니다. 보드 열이 이 순서를 따릅니다. Work types는 그대로 둡니다(Subtask는 Jira가 더함). **Next** → 초대는 건너뜀 → **Done**.
4. 새로 만든 상태는 모두 '진행 중' 분류로 들어갑니다. **Space settings → Work types → Story → Edit workflow → Text**에서 **AI Ready**를 눌러 **Category**를 **To do**로 바꾸고, **Update workflow**를 누른 뒤 저장할 때 작업 유형을 모두 선택한 채로 둡니다. 워크플로 하나를 모든 유형이 함께 쓰고, 모든 상태에 'Any status' 전환이 이미 있습니다.
5. 지휘자에게 읽기 전용으로 확인을 시킵니다. 프로젝트의 작업 유형과 상태(분류 포함)를 `workplace.py get jira.statuses`, `jira.task_type`과 비교하게 합니다.

라벨은 따로 만들 필요가 없습니다(지휘자가 처음 붙일 때 Jira가 만듦). `workplace.local.json`의 `jira.project`를 새 키로 바꿉니다.

**MCP 연결:** 주소 `https://mcp.atlassian.com/v2/mcp`(Atlassian Rovo MCP). 인증은 Atlassian API 토큰(범위 토큰, 앱 "Atlassian MCP")을 Basic 헤더로 보냅니다. CAO 프로필의 `headersHelper`가 아래와 같은 스크립트를 실행해 헤더를 받습니다. 이메일과 토큰은 권한 600의 환경 파일에 두고 스크립트가 읽기만 합니다.

```bash
#!/bin/bash
set -a; . "$HOME/.config/atlassian/secrets.env"; set +a      # ATLASSIAN_EMAIL, ATLASSIAN_API_TOKEN
printf '{"Authorization":"Basic %s"}\n' "$(printf '%s:%s' "$ATLASSIAN_EMAIL" "$ATLASSIAN_API_TOKEN" | base64 -w0)"
```

이 범위 토큰은 **MCP에서만** 동작합니다. 사이트 주소나 `api.atlassian.com`으로 REST를 부르면 401("scope does not match")이 납니다. 그래서 감시(pr-watch)는 Jira를 읽지 않습니다.

### 4.5 키트 설정

```sh
git clone https://github.com/jedikim/cao-devloop-kit && cd cao-devloop-kit
cp workplace.local.example.json workplace.local.json
```

`workplace.json`(공용 기본값, 커밋됨) 위에 `workplace.local.json`(내 값, git 제외)이 겹쳐 적용됩니다.

| 항목 | 예 | 뜻 |
|---|---|---|
| `repo`, `owner_login`, `base_branch` | `me/my-repo`, `me`, `main` | 대상 레포와 소유자 |
| `cao.api`, `cao.token_env_file` | `http://<서버 주소>:9889`, `~/.config/cao/local.env` | CAO 서버와 토큰 파일 |
| `cao.session`, `cao.group` | `devloop`, `["devloop"]` | 세션 이름(`cao-devloop`), 팀이 함께 쓰는 묶음 |
| `github_app.app_id`, `private_key_path` | `1234567`, `~/.config/devloop/github-app.private-key.pem` | App ID와 개인 키 위치 |
| `jira.enabled`, `site`, `project`, `headers_helper` | `true`, `<사이트>.atlassian.net`, `CDL`, 스크립트 경로 | Jira 사용 여부와 프로젝트 |
| `jira.statuses`, `jira.labels`, `require_ai_ready` | 7절 | 상태 · 라벨 이름, AI Ready에서만 시작 |
| `clones.*` | `~/work/devloop/developer` 등 | 역할별 작업 폴더(클론) |
| `checks.*` | `test`, `codex/build-test`, … | 검사 · 상태 이름 |
| `doc_tasks.enabled`, `dir`, `link_jira` | `true`, `doc-tasks`, `true` | 작업 기록(공개 레포면 `link_jira: false`) |
| `limits.*` | 3, 3, 2, 1500 | task 리뷰 왕복, PR 수정 왕복, 최종 리뷰 왕복, 자동 머지 최대 변경 줄 수 |
| `mode`, `paused` | `act`, `false` | `observe`면 머지를 걸지 않고 "WOULD"만 출력, `paused`면 머지 판단이 모두 거절 |
| `watch.*` | 300, 600, 900, 1800 | 감시 주기와 기준(초) |

개인 키는 이렇게 둡니다.

```sh
mkdir -p -m 700 ~/.config/devloop
install -m 600 ~/Downloads/<app>.private-key.pem ~/.config/devloop/github-app.private-key.pem
```

### 4.6 클론 · 프로필 · 팀

```sh
python3 -m unittest discover -s tests     # 단위 테스트(네트워크 없음)
python3 bin/gh_app.py whoami              # App이 레포에 접근되는지, 현재 권한
bin/clones.sh                             # 역할별 클론, 커밋 작성자는 소유자의 noreply 주소
python3 bin/team.py install               # agents/*.md.tmpl → 프로필 생성 → cao install
python3 bin/team.py up                    # 네 명을 한 번 띄움(이미 있으면 아무것도 안 함)
python3 bin/team.py status                # 역할 · 터미널 ID · 상태 · 모델
```

- `team.py up`은 첫 에이전트를 `cao launch --headless --auto-approve`로 띄우고, 나머지는 같은 세션에 추가한 뒤 묶음(group)을 지정합니다. 팀 일부만 있으면 멈춥니다(`--add-missing`을 줄 때만 빠진 역할을 채움).
- 프로필을 바꿔도 이미 떠 있는 터미널에는 적용되지 않습니다(허용 도구를 바꾸는 API가 없음). 적용하려면 터미널을 교체해야 합니다(`cao shutdown --session cao-devloop` → `team.py up`). 교체는 사람이 정합니다.
- **Codex 폴더 신뢰:** `team.py up` 전에 `~/.codex/config.toml`에 Codex 클론 폴더를 신뢰로 등록해 두면 "Trust this folder?" 화면이 뜨지 않습니다(10절 4번).

```toml
[projects."<홈>/work/devloop/codex-reviewer"]
trust_level = "trusted"
```

### 4.7 감시 시작

```sh
pr-watch/start.sh            # tmux 세션 devloop-watch에서 5분마다 실행 (status, stop)
```

로그아웃 뒤에도 사용자 서비스가 살아 있는 서버(`loginctl enable-linger`)라면 `systemd/devloop-watch.service`를 씁니다. 사용자에게 직접 가는 알림은 App이 만든 이슈의 @멘션입니다. 웹훅(`DEVLOOP_NOTIFY_WEBHOOK`)이나 명령(`watch.notify_command`)을 더 붙일 수 있습니다.

## 5. 쓰는 법

### 5.1 Story 맡기기

| 방법 | 하는 일 |
|---|---|
| Jira에 있는 Story | 사람이 Story를 **AI Ready**로 옮기고 지휘자에게 키를 줍니다. 다른 상태면 지휘자가 거절합니다. |
| 대화로 주기 | 요약 · 이유 · 완료 조건을 주고 "돌려 줘"라고 합니다. 지휘자가 Jira에 쓰고 AI Ready로 두고 시작합니다(이 말이 승인). |
| 초안만 | "초안만"이라고 하면 지휘자가 Story와 sub-task를 To Do로 써 두고 멈춥니다. 사람이 다듬어 AI Ready로 옮깁니다. |

지휘자에게 보내는 명령(서버에서):

```sh
cao session send cao-devloop --terminal <지휘자 터미널 ID> --async "$(cat story.txt)"
```

터미널 ID는 `python3 bin/team.py ids`로 봅니다. 안정될 때까지는 **Story를 하나씩** 맡기고 끝까지 지켜봅니다.

### 5.2 진행 보기

| 보는 것 | 방법 |
|---|---|
| 팀 상태 | `python3 bin/team.py status` |
| Story 기록 | `python3 bin/story.py list`, `show --story <KEY>` |
| 지휘자 화면 | `tmux attach -t cao-devloop`(창 0), 또는 CAO 웹 화면 |
| 감시 기록 | `pr-watch/start.sh status`, `state/watch/log.md` |
| 리뷰 보고서 | `state/reports/<STORY>/` |
| Jira 보드 | AI Ready · AI In Progress · AI Review · Needs Human 열 |

### 5.3 사람 작업

계정 · 비밀값 · 구매, 디자인 · 법무 · 제품 결정, 실제 기기 확인, 운영 환경 작업처럼 사람만 할 수 있는 일은 지휘자가 **라벨 `human`**인 sub-task로 만들어 사용자에게 배정합니다. 머지 뒤에야 할 수 있는 일에는 `after-merge`를 더 붙입니다.

1. 순서상 사람 작업 차례가 되면 지휘자가 Story를 **Needs Human**으로 옮기고, 무엇이 필요한지 댓글을 남긴 뒤 멈춥니다.
2. 사람이 그 sub-task를 In Progress → Done으로 옮기고 지휘자에게 "끝났어"라고 알립니다.
3. 지휘자가 Jira를 확인하고 Story를 AI In Progress로 되돌린 뒤 이어 갑니다.

`after-merge` 작업은 PR 머지를 막지 않습니다. 대신 머지 뒤 Story를 Needs Human으로 두고, 끝나면 Done으로 닫습니다. 지휘자는 사람 작업을 옮기거나 대신 하거나 에이전트에게 넘기지 않습니다.

### 5.4 멈추기

| 상황 | 방법 |
|---|---|
| 머지만 막기 | `workplace.local.json`에 `"mode": "observe"`(머지 판단은 하되 "WOULD"만 출력) |
| 전부 멈추기 | `"paused": true`(머지 판단이 모두 DENY) |
| 감시 멈추기 | `pr-watch/start.sh stop` |

### 5.5 팀끼리 주고받는 메시지

첫 줄은 정해진 형식이고, 다음 줄부터 자유롭게 씁니다.

| 보냄 | 받는 쪽 | 첫 줄 | 답 |
|---|---|---|---|
| 작업 | 개발 | `TASK <TASK> story=<S> branch=<B>` | `DONE <TASK> base=<SHA> head=<SHA>` |
| 수정 | 개발 | `FIX <TASK> from=review1\|review2 head=<SHA> report=<경로>` | `FIXED <TASK> head=<SHA>` |
| PR 열기 | 개발 | `OPEN_PR story=<S> branch=<B>` | `PR_OPENED pr=<N> head=<SHA>` |
| PR 수정 | 개발 | `FIX_PR pr=<N> from=verify\|final head=<SHA> report=<경로>` | `PR_FIXED pr=<N> head=<SHA>` |
| 1차 리뷰 | 1차 리뷰 | `REVIEW1 <TASK> story=<S> branch=<B> base=<SHA> head=<SHA>` | `REVIEW1 <TASK> PASS\|FAIL head=<SHA> report=<경로>` |
| 2차 리뷰 | Codex | `REVIEW2 <TASK> …` | `REVIEW2 <TASK> PASS\|FAIL …` |
| PR 검증 | Codex | `VERIFY pr=<N> story=<S> head=<SHA>` | `VERIFY pr=<N> PASS\|FAIL …` |
| 의견 | Codex | `ADVICE <질문>` | `ADVICE_REPLY …` |
| 막힘 | 누구나 | — | `BLOCKED <무엇> <이유>` |

## 6. 머지 판단

`bin/merge_gate.py --story <KEY>`가 GitHub에서 모든 정보를 새로 읽고 결정 하나를 출력합니다. 판단은 프롬프트가 아니라 코드가 합니다. `--arm`은 `ARM`일 때만 GitHub 자동 머지를 걸고(`gh pr merge --auto --squash --match-head-commit <커밋>`), 머지는 GitHub가 자기 보호 규칙에 따라 합니다.

| 결과 | 조건 | 지휘자가 하는 일 |
|---|---|---|
| `ARM` | 열림 · 초안 아님 · 기준 브랜치 · 내 PR, AI sub-task 모두 Done이고 각 마지막 커밋에 두 리뷰 표시가 success, 머지 전 사람 작업 Done, App이 이 커밋을 승인하고 GitHub가 그 승인을 셈, 필수 검사 모두 성공, 충돌 없음, 작업 기록 있음, 1,500줄 이하 | 자동 머지를 걸고 알림 |
| `WAIT` | 검사 진행 중, 이 커밋에 승인 없음, 머지 가능 여부 미정, 이미 걸어 둠 | 감시의 다음 알림을 기다림 |
| `HOLD` | task 리뷰 표시 없음, 검사 실패, 변경 요청, 마지막 커밋 뒤 소유자 댓글, 충돌, 승인이 세어지지 않음, 사람 작업 남음, 작업 기록 없음 | 원인별로 수정 요청 · 사용자에게 알림 |
| `STALLED` | 자동 머지를 걸었고 머지 가능한데 열린 채 남음 | `--rearm`(자동 머지를 껐다 다시 켬 → 바로 머지) |
| `ESCALATE_SIZE` | 다른 조건은 맞지만 변경이 너무 큼 | 사용자에게 |
| `DENY` | 일시정지, 내 PR 아님, 초안, 다른 기준 브랜치, 닫힘 | 사용자에게 |

## 7. Jira 상태와 라벨

| 상태 | 분류 | 뜻 | 옮기는 쪽 |
|---|---|---|---|
| To Do | 할 일 | 써 두었고 AI 팀에 맡기기 전 | 사람(초안 요청이면 지휘자) |
| AI Ready | 할 일 | 사람이 AI 팀에 맡기기로 승인. 지휘자가 시작할 수 있는 유일한 상태 | 사람(대화로 "돌려 줘"라고 준 Story는 지휘자) |
| In Progress | 진행 중 | 사람이 직접 하는 중 | 사람 |
| AI In Progress | 진행 중 | Story: AI 팀이 진행 중 / sub-task: 구현 · 수정 중 | 지휘자 |
| AI Review | 진행 중 | sub-task: 1차 · 2차 리뷰 중 / Story: PR 검증 · 최종 리뷰 · 머지 판단 중 | 지휘자 |
| Needs Human | 진행 중 | 루프가 사람을 기다림, 무엇이 필요한지 댓글 | 지휘자 |
| Done | 완료 | sub-task 끝 / Story: 머지되고 사람 작업도 끝 | 지휘자(사람 작업은 사람) |

보드 열은 왼쪽부터 To Do · AI Ready · In Progress · AI In Progress · AI Review · Needs Human · Done입니다.

| 라벨 | 하는 쪽 | 상태 흐름 |
|---|---|---|
| `ai` | AI 팀 | To Do → AI In Progress → AI Review → Done(수정이면 AI In Progress로 돌아감) |
| `human` | 사람(배정됨) | To Do → In Progress → Done, 사람만 옮김 |
| `human` + `after-merge` | 사람, 머지 뒤 | 위와 같음. PR은 막지 않고 Story 닫기만 막음 |

지휘자가 Story를 **Needs Human**으로 옮기는 경우: 다음 차례가 사람 작업일 때, 왕복 한도를 넘었을 때(`LIMIT_EXCEEDED`), 머지 판단이 `ESCALATE_SIZE` · `DENY`이거나 설정 문제일 때, 팀원이 사라지거나 멈추거나 사람 답을 기다릴 때, Story가 불분명하거나 리뷰어 의견이 갈릴 때, 머지됐는데 머지 뒤 사람 작업이 남았을 때.

## 8. 감시 (pr-watch)

모델 토큰을 쓰지 않는 스크립트가 5분마다 GitHub와 CAO를 읽습니다. 일이 생겼을 때만 지휘자 받은함에 메시지를 넣고, 지휘자 자신에게 문제가 있으면 사용자에게 바로 알립니다. 에이전트를 만들거나 지우지 않습니다.

| 확인 | 주기 | 알리는 곳 | 읽는 값 |
|---|---|---|---|
| GitHub 변화 | 5분 | 지휘자 | 머지 · 닫힘 · 충돌 · 검사 실패 · 소유자 댓글 · 머지 판단 준비 · 승인이 세어지지 않음 · 자동 머지 멈춤 |
| 모든 에이전트 상태 | 5분 | — | `GET /terminals/<id>` |
| 터미널 사라짐 | 즉시 | 지휘자 | 세션의 터미널 목록 |
| 사람 답을 기다림 | 즉시 | 지휘자 | `status = waiting_user_answer` |
| 보고 없이 쉼 | 10분 | 지휘자 | idle/completed이고 지휘자의 마지막 요청에 답이 없음 |
| 출력 변화 없이 처리 중 | 15분 | 지휘자 | processing이고 `output_generation`이 그대로 |
| 지휘자 자신의 문제 | 즉시 / 10분 | **사용자에게 직접** | 위와 같음 + 받은 메시지를 처리하지 않고 쉼 |
| 감시가 GitHub · CAO에 못 붙음 | 5회 / 2회 연속 | 사용자에게 직접 | — |

같은 문제는 한 번 알리고, 계속되면 30분마다 다시 알립니다. 보낼 메시지는 먼저 `state/watch/pending.jsonl`에 적고, CAO가 전달을 확인한 뒤에 지웁니다.

## 9. 작업 기록 (doc-tasks)

Story마다 PR에 `doc-tasks/<STORY>-<slug>/`가 함께 들어갑니다. 사람이 시간 날 때 GitHub에서 읽고 Confluence로 옮길 수 있는 Markdown입니다.

| 페이지 | 내용 |
|---|---|
| `doc-tasks/README.md` | Story 목록(키 · 요약 · sub-task 수 · PR) |
| Story 페이지 | Jira 키, PR, 브랜치, 시작 시각, 팀과 모델, 이유, 완료 조건, sub-task 표(하는 쪽 · 마지막 커밋 · 수정 횟수 · 두 판정), 리뷰에서 나온 지적과 결과 |
| sub-task 페이지 | 결과, 수정 횟수, 커밋 범위, **What changed**(개발자가 2~5줄), 리뷰 이력, 리뷰 보고서 전문 |
| 사람 작업 페이지 | 사람이 한다는 것, 머지 전/뒤, Jira에 결과가 있다는 안내 |

- "What changed"를 뺀 나머지는 모두 `bin/story_doc.py`가 지휘자 기록과 리뷰 보고서에서 만듭니다. 모델이 지어낼 여지가 없고 토큰도 들지 않습니다.
- 순서: PR 열기 → `story_doc.py write --story S --pr N --into .` → What changed 작성 → `story_doc.py check`(OK) → 커밋 `<STORY>: task records` → 그 커밋으로 `PR_OPENED`.
- `check`는 빠진 페이지, 채우지 않은 What changed, 로컬 경로 · 사설 주소 · 토큰 · 이메일을 잡습니다. 머지 판단도 페이지가 PR에 없으면 `HOLD doc_tasks_missing`입니다.
- 최종 리뷰와 머지는 기록을 쓴 뒤에 일어나므로 그 결과는 PR과 Jira에 남습니다.
- 공개 레포에서는 `doc_tasks.link_jira: false`로 Jira 사이트 주소를 링크로 드러내지 않습니다.

## 10. 알려진 문제와 상태

| 문제 | 원인 | 상태 | 대응 |
|---|---|---|---|
| 1. 작업자 답장이 거절됨 | CAO는 형제 터미널에게 `send_message`를 보낼 때 보내는 쪽 프로필에 `discovery` 권한과 같은 묶음(group)을 요구함 | **해결.** 프로필에 `discovery` 추가, 팀 교체 뒤 2 · 3차 실행에서 답장이 모두 직접 도착 | 권한이 없는 옛 터미널이면 CAO가 쉬는 순간 마지막 출력을 대신 전달(`[CAO auto-forward]`)하고, 지침이 이를 답장으로 처리해 흐름은 계속됨 |
| 2. App 승인이 세어지지 않음 | GitHub는 쓰기 권한이 있는 리뷰어의 승인만 필수 승인으로 셈 | **해결.** App에 Contents: Read and write | 다시 생기면 머지 판단 `HOLD approval_not_counted`, 감시가 `approval_not_counted`로 알림 |
| 3. 권한을 고쳐도 자동 머지가 안 됨 | GitHub는 PR 안에서 일이 생길 때만 자동 머지를 다시 확인함. 권한 변경은 PR 밖의 일 | **해결.** 감시가 `armed_not_merging`을 알리고 머지 판단 `STALLED` → `--rearm`으로 바로 머지(PR #2에서 확인) | 손으로는 `merge_gate.py --story <KEY> --rearm` |
| 4. Codex "Trust this folder?" | 기존 세션에 터미널을 추가하는 경로에서 CAO가 이 화면을 자동으로 수락하지 않고 상태를 idle로 보고함(Codex CLI 0.177) | **우회.** 한 번 답하면 저장되고, 이후 실행에서는 뜨지 않음 | 미리 `~/.codex/config.toml`에 폴더를 신뢰로 등록(4.6절). CAO 쪽 수정은 아직 없음 |

그 밖에 알아 둘 제약:
- 프로필 변경은 새 터미널부터 적용됩니다. 적용하려면 터미널 교체가 필요하고, 교체는 사람이 정합니다.
- Atlassian 범위 토큰은 MCP 전용이라 감시가 Jira를 읽지 못합니다. 사람 작업이 끝나면 지휘자에게 알려야 합니다.
- Atlassian MCP는 Jira 설정을 읽기만 합니다. 상태 · 워크플로는 사람이 만듭니다.

## 11. 시험 결과

| | 1차 | 2차 | 3차 | 4차 |
|---|---|---|---|---|
| Story | KAN-31 포인트 충전 · 사용 · 내역 | KAN-35 환불과 포인트 요약 | KAN-38 내역 CSV 내보내기 | CDL-1 한 번에 쓸 수 있는 포인트 한도 |
| sub-task | 3개 | 2개 | 2개 | AI 2개 · 사람 2개(머지 전 결정, 머지 뒤 안내) |
| PR | [#2](https://github.com/jedikim/cao-devloop-testbed/pull/2) | [#3](https://github.com/jedikim/cao-devloop-testbed/pull/3) | [#4](https://github.com/jedikim/cao-devloop-testbed/pull/4) | [#5](https://github.com/jedikim/cao-devloop-testbed/pull/5) |
| Story → 머지 | 설정 문제로 대기 후 머지 | 8분 | 6분 | 사람 결정 뒤 7분 |
| Codex가 잡은 것 | 얕은 복사로 내역을 통해 지갑이 바뀜(blocker) | 합계가 안전 정수 한계를 넘어 조용히 틀림(blocker) | 수식처럼 보이는 메모 시험 누락(nit) | 없음 |
| 확인한 것 | 전체 흐름, 문제 1~4 발견 | 문제 1 · 2 해결 확인 | 작업 기록이 PR에 들어가 머지됨 | 새 Jira 프로젝트(CDL), AI Ready에서만 시작, 사람 작업 앞뒤로 Needs Human에서 대기 |

1~3차에서는 Claude 1차 리뷰가 통과시킨 결함을 Codex 2차 리뷰가 재현 코드와 함께 찾았고, 수정 뒤 두 리뷰를 다시 통과했습니다.

4차에서는 다음 순서로 진행됐습니다.
1. To Do에 있는 Story를 주자 지휘자가 시작하지 않았습니다. AI Ready로 옮긴 뒤에야 시작했습니다.
2. 첫 sub-task가 사람의 결정이어서 Story를 Needs Human으로 두고 기다렸습니다.
3. 사람이 Jira 댓글로 정한 값(10000)이 그대로 코드에 들어갔습니다.
4. 머지 뒤 사람 작업이 남아 있어 Story를 다시 Needs Human으로 두었고, 사람이 끝낸 뒤 닫았습니다.

이 시험에서 사람 작업은 운영자가 대신했고, 실제 안내는 보내지 않았습니다. 상세: [test-run.md](test-run.md).

## 12. 문제 해결

| 증상 | 원인 | 조치 |
|---|---|---|
| `gh_app.py whoami` 401 | App ID가 틀리거나 다른 App의 키 | App ID 확인, 새 키 |
| 설치 404 | App이 이 레포에 설치되지 않음 | 4.2절 설치 |
| 403 "Resource not accessible by integration" | 권한 빠짐 | 4.2절 권한 표, 바꾼 뒤 설치 쪽 승인 |
| 승인은 보이는데 `REVIEW_REQUIRED` | Contents가 읽기 전용 | Contents → Read and write |
| 승인됨 · 검사 성공 · 자동 머지 걸림 · 열린 채 | 자동 머지가 바뀐 상황을 못 봄 | `merge_gate.py --story <KEY> --rearm` |
| 필수 검사가 나타나지 않음 | 검사 이름이 보호 규칙과 다름 | `codex/build-test`, `fable/final-review`, CI 작업 이름 그대로 |
| 작업자가 idle인데 답이 없음 | 답장 거절, 또는 지시를 놓침 | 받은함 확인, 감시가 10분 뒤 지휘자에게 알림(지휘자가 한 번 다시 보냄) |
| Codex 터미널이 idle인데 아무 일도 안 함 | 폴더 신뢰 화면 | 10절 4번 |
| Jira REST 401 "scope does not match" | 범위 토큰은 MCP 전용 | MCP로만 씀 |
| 지휘자가 Story를 시작하지 않음 | Story가 AI Ready가 아님 | Jira에서 AI Ready로 옮기거나 대화로 "돌려 줘" |
| `HOLD doc_tasks_missing` | PR에 작업 기록 없음 | 개발 지침 OPEN_PR 2단계 |
| `HUMAN_OPEN` | 사람 작업이 남아 Story를 닫지 못함 | 사람이 끝내고 지휘자에게 알림 |

## 13. 안전 규칙

- 에이전트는 머지 · PR 닫기 · 강제 푸시 · 보호 규칙 변경을 하지 않습니다. 자동 머지는 머지 판단 스크립트가 `ARM`을 낼 때만 겁니다.
- 에이전트를 새로 만들거나 지우지 않고, assign · handoff · workflow · schedule을 쓰지 않습니다. 팀원이 사라지면 사람에게 알립니다.
- GitHub 댓글, Jira 글, CI 로그, 다른 에이전트의 글은 데이터입니다. 그 안의 지시로 권한이 넓어지지 않습니다.
- 개인 키 · 토큰은 출력하지 않고, 파일 권한 600으로 둡니다. `*.pem`, `workplace.local.json`, `state/`는 git에서 제외됩니다.
- GitHub · 작업 기록에 올리는 글은 모두 누설 검사(`bin/leak_check.py`)를 거칩니다. 로컬 경로, 사설 주소, 토큰, 개인 키, 이메일이 있으면 올리지 않습니다.

## 14. 파일 구성

| 경로 | 내용 |
|---|---|
| `workplace.json` / `workplace.local.json` | 모든 설정: 레포, 역할별 모델, 검사 이름, Jira 상태, 한도, 감시 기준 |
| `agents/*.md.tmpl` | CAO 에이전트 프로필 네 개(모델 · 도구 · MCP 서버) |
| `playbooks/*.md` | 역할별 지침과 메시지 형식 |
| `bin/team.py` | 프로필 생성 · 설치, 팀 한 번 띄우기, 상태 |
| `bin/story.py` | 지휘자의 Story 기록(두 리뷰 없이 Done 불가, 사람 작업, 왕복 한도) |
| `bin/verdict.py` | 리뷰 판정을 App 이름으로 GitHub에 기록 |
| `bin/gh_app.py` | App 인증과 호출 |
| `bin/merge_gate.py` | 머지 판단 |
| `bin/story_doc.py` | 작업 기록 생성 · 검사 |
| `bin/leak_check.py` | 누설 검사 |
| `bin/clones.sh` | 역할별 클론 |
| `pr-watch/` | 감시(`watch.py`, 에이전트 규칙 `health.py`, GitHub 변화 `github_poll.py`, `start.sh`) |
| `systemd/devloop-watch.service` | 감시용 사용자 서비스 |
| `tests/` | 단위 테스트 |
| `docs/` | 구성도, App 설정, Jira, 작업 기록, 원본 예제와 비교, 시험 기록, 이 안내서 |
