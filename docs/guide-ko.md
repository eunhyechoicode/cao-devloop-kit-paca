# CAO devloop 키트 안내서

**Jira에서 Story를 위임하면 AI 팀이 이어받아 Task로 나눠 구현합니다. Task마다 어려운 정도에 맞는 줄(`normal` · `hard`)에서 개발 · 리뷰 · 거르기를 거치고, PR을 빌드 · 테스트하고, 지휘자가 Story의 수용 기준을 하나씩 확인(Acceptance Review)한 뒤 GitHub 자동 머지까지 진행합니다. 결과는 사람의 Story로 돌아옵니다.** 사람은 Story를 위임하고, 사람만 할 수 있는 일을 맡고, 멈췄을 때 답하고, 결과를 회수합니다.

이 문서는 설치부터 운영, 알려진 문제, 시험 결과까지 한곳에 모은 한국어 안내서입니다. 영어 문서는 같은 내용을 주제별로 나눠 둔 것입니다([README](../README.md), [github-app.md](github-app.md), [jira.md](paca.md), [doc-tasks.md](doc-tasks.md), [test-run.md](test-run.md), [compared-with-super-agent.md](compared-with-super-agent.md)).

## 1. 레포

| 레포 | 주소 | 내용 |
|---|---|---|
| 키트 | https://github.com/jedikim/cao-devloop-kit | 에이전트 프로필 · 지침 · 스크립트 · 감시 · 테스트 · 문서 |
| 시험 레포 | https://github.com/jedikim/cao-devloop-testbed | 전체 흐름을 실제로 돌려 본 Node.js 포인트 지갑 예제(PR #2 · #3 · #4, `doc-tasks/`) |
| CAO 원본 | https://github.com/awslabs/cli-agent-orchestrator | 에이전트 실행 · 메시지 전달 기반, 참고한 예제 `examples/super-agent` |

## 2. 구성

### 2.1 팀과 모델

| 역할 | 모델 · effort | 하는 일 |
|---|---|---|
| `conductor` (지휘자) | Claude Fable 5.2 (`claude-fable-5-2`) · 모델 기본값 | 사용자와 대화하는 유일한 창구. 위임된 Jira Story 접수, Task · Bug 작성과 연결, Task마다 **개발 방향**을 적고 **줄**을 고름, 작업 배분, 기록, PR의 **Acceptance Review**, 머지 판단 실행, 결과 보고 |
| `developer` (개발) | Claude Opus 5.5 (`claude-opus-5-5`) · medium | `normal` 줄 Task의 코딩과 수정, PR 열기, 작업 기록의 "What changed" 작성 |
| `developer_hard` (개발) | Claude Opus 5.5 · xhigh | `hard` 줄 Task의 코딩과 수정 |
| `reviewer` (리뷰) | GPT-6.3-Astra (`gpt-6.3-astra`) · medium | `normal` 줄 Task의 커밋 리뷰 |
| `reviewer_hard` (리뷰) | GPT-6.3-Astra · high | `hard` 줄 Task의 커밋 리뷰, PR을 받아 빌드 · 테스트, 의견 요청에 답 |
| `filter` (거르기) | Claude Sonnet 5.5 (`claude-sonnet-5-5`) · low | `normal` 줄 리뷰가 낸 blocker 가운데 실제로 성립하는 것만 남김 |
| `filter_hard` (거르기) | Claude Opus 5.5 · medium | `hard` 줄에서 같은 일 |

**줄(lane).** 지휘자가 Story를 나눌 때 Task마다 줄을 하나(`normal` 보통 또는 `hard` 어려움) 고르고, 그 Task의 개발 · 리뷰 · 거르기는 모두 그 줄의 에이전트가 합니다. 상태를 기억하는 코드, 순서나 시간에 따라 결과가 달라지는 코드, 돈 · 포인트가 움직이는 코드, 보안 · 데이터 손실과 닿는 코드, 여러 부분에 걸친 코드는 `hard` 줄이고, 판단이 서지 않으면 `hard` 줄입니다. `normal` 줄 Task가 두 번 고쳐도 통과하지 못하면 그 뒤의 리뷰와 거르기는 `hard` 줄이 맡습니다(수정은 그 Task를 쓴 개발이 계속 맡음).

**개발 방향.** 지휘자는 Task를 보내기 전에 코드를 읽고 5~10줄로 적습니다: 이 레포가 이미 쓰는 방식, 고칠 파일, 다시 쓸 기존 코드, 테스트 방법, 하지 말 것. 코드는 적지 않습니다. 리뷰에는 이 방향을 보내지 않습니다. 리뷰는 결과를 보고, 지휘자의 방향이 틀렸을 때도 걸러야 하기 때문입니다.

일곱 명은 CAO 세션 하나(`cao-devloop`)에 **한 번만** 띄우고 계속 다시 씁니다. 키트는 에이전트를 스스로 새로 만들거나 지우지 않습니다. 모델과 effort는 `workplace.json`의 `team.<역할>.model` · `team.<역할>.effort`에서 바꿉니다. effort는 프로필에 들어가 Claude Code에는 `--effort`, Codex에는 `model_reasoning_effort`로 넘어가고, `effort`가 없는 역할은 모델 기본값으로 돕니다. 바꾼 값은 `team.py install` 뒤에 띄운 에이전트부터 적용됩니다.

### 2.2 GitHub 신원 두 개

GitHub는 PR 작성자가 자기 PR을 승인하지 못하게 합니다. 그래서 계정 하나로는 "승인 1건" 규칙을 채울 수 없습니다. 키트는 두 번째 계정을 만드는 대신 GitHub App을 씁니다.

| 신원 | 쓰는 쪽 | 하는 일 |
|---|---|---|
| 내 계정 (`gh` CLI) | `developer` · `developer_hard`, `merge_gate.py` | 브랜치 푸시, PR 열기, 자동 머지 걸기 |
| GitHub App (`<앱 이름>[bot]`) | `reviewer` · `reviewer_hard` · `filter` · `filter_hard`, `conductor`, `pr-watch` | task 리뷰 · 거르기 상태 표시, `codex/build-test` · `fable/final-review` 검사 결과, 최종 승인 · 변경 요청, 리뷰 기록 댓글, 사용자 알림 이슈 |

### 2.3 흐름

![구성도](architecture.svg)

```
사람: 원본 Story를 Ready → Delegated
 ↓ Jira 자동화: AI 프로젝트에 Story를 만들고 연결한 뒤 To Do → Ready
 ↓ jira-dispatch: 팀이 비어 있으면 Ready Story 하나를 지휘자에게 전달
 1  conductor(지휘자): Story 접수(In Progress) → Task 2~5개를 만들어 Story에 연결 (AI 작업 ai, 사람 작업 human)
      AI 작업마다 줄을 고름: normal(보통) 또는 hard(어려움)
 2  Task마다 순서대로
      conductor가 코드를 읽고 개발 방향을 적음 (코드는 적지 않음)
      위험한 작업은 먼저 reviewer_hard에게 설계를 물어봄 ("무엇이 이 설계를 깨는가?")
      AI 작업:  developer → reviewer → filter → PASS면 Done (hard 줄이면 developer_hard → reviewer_hard → filter_hard)
                 filter: 리뷰가 PASS든 FAIL이든 같은 커밋에서 보고서의 blocker를
                 하나씩 확인해, 재현되는 것만 남기고 나머지는 이유를 적어 뺌
                 filter가 FAIL이면 그 Task를 쓴 developer(또는 developer_hard)가 고치고, 리뷰부터 다시
                 normal 줄 Task를 두 번 고친 뒤의 리뷰 · 거르기는 hard 줄(reviewer_hard · filter_hard)이 맡음
      사람 작업: Story를 Blocked로 두고 사람이 끝낼 때까지 기다림
 3  developer가 PR을 열고 작업 기록(doc-tasks/)을 커밋
 4  reviewer_hard가 PR을 받아 빌드 · 테스트 (Testing)
 5  conductor의 Acceptance Review (Review, App 이름으로 승인 또는 변경 요청)
      Story의 수용 기준마다 그것을 하는 코드와, 없으면 실패할 테스트를 확인
      4 · 5에서 결함이 나오면: 새 Bug를 연결 → 2번 과정(리뷰와 거르기) → 작업 기록 갱신 → 4번부터 다시
 6  머지 판단 스크립트가 ARM → GitHub 자동 머지 (너무 크거나 특별 지정된 PR만 사람 승인)
 7  머지 뒤 사람 확인이 남았으면 Blocked로 대기 → 결과 요약 저장 → Done
 ↓ Jira 자동화: 상태와 결과를 원본에 기록
사람: 원본 Story를 Delegated → Review → Done
```

모든 Task와 Bug는 리뷰를 거친 뒤 거르기를 **같은 커밋에서** 통과해야 Done이 됩니다. 스크립트(`story.py`)가 이를 강제하고, 어느 역할에게 보낼지도 스크립트가 알려 줍니다(`to=<역할>`). 개발에게는 거르기가 남긴 목록 하나만 갑니다. 뺀 blocker와 그 이유는 보고서와 Task의 Jira 댓글에 남습니다. 리뷰 뒤에 커밋이 바뀌면 그 판정은 무효(STALE)가 됩니다. PR을 연 뒤의 수정도 같은 리뷰를 거칩니다.

## 3. 준비물

| 항목 | 내용 | 시험한 버전 |
|---|---|---|
| CAO 서버 | 2.6 이상, GitHub `main` 소스로 설치 | 2.6.0 (`main`, 커밋 `6673446`) |
| Claude Code | 지휘자 · 개발 · 거르기 | 2.1.346 |
| Codex CLI | 리뷰 | 0.177.4 |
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
| Checks | Read and write | `codex/build-test`, `fable/final-review`, `devloop/merge-policy` 검사 | 검사 결과를 못 올림(403) |
| Commit statuses | Read and write | `devloop/review`, `devloop/review-filter` | task 리뷰 · 거르기 표시를 못 올림(403) |
| Contents | **Read and write** | App의 승인을 GitHub가 필수 승인으로 세게 함(App으로 푸시하지는 않음) | 승인은 보이지만 `REVIEW_REQUIRED`로 머지가 막힘 |
| Issues | Read and write | 리뷰 기록 댓글, 사용자 알림 | 기록 · 알림 없음 |
| Pull requests | Read and write | 최종 승인 · 변경 요청 | Acceptance Review를 못 올림(403) |
| Metadata | Read-only | GitHub 필수 | — |

나머지 권한과 Account permissions는 모두 No access로 둡니다.

**키와 설치:**
1. App 설정 화면에서 App ID를 적어 둡니다(비밀 아님).
2. Credentials → Key pairs → New key로 개인 키(`.pem`)를 받습니다. 화면이 예전 형태면 Private keys → Generate a private key입니다. 이 파일은 App의 비밀번호이므로 레포 · 대화 · 문서에 넣지 않습니다.
3. App 설정 화면 → Install App → 계정 옆 Install → Only select repositories → 대상 레포 → Install.

**권한을 나중에 바꿀 때:** 바꾼 권한은 설치한 계정이 승인해야 적용됩니다. GitHub가 메일을 보내며, 메일이나 Settings → Applications → Installed GitHub Apps → Configure에서 승인합니다. 적용된 뒤에도 이미 자동 머지를 걸어 둔 PR은 열린 채 남을 수 있습니다(10절 3번).

### 4.3 대상 레포

1. CI 작업 이름을 정합니다(시험 레포는 `test`).
2. `AGENTS.md`에 에이전트 규칙을 적고, `CLAUDE.md`에는 `@AGENTS.md` 한 줄을 둡니다. 시험 레포의 [AGENTS.md](https://github.com/jedikim/cao-devloop-testbed/blob/main/AGENTS.md)를 본보기로 씁니다. Story 하나 = 브랜치 `story/<KEY>-<slug>` 하나 = PR 하나, 커밋은 Task · Bug 키로 시작, 강제 푸시 · rebase · amend 금지, 머지 금지, 작업 기록 규칙.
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

**사람 승인이 필요한 PR(선택):** 대부분의 PR은 사람 승인 없이 머지됩니다. 변경이 1,500줄을 넘거나 승인 담당자가 GitHub PR에 `human-approval` 라벨을 붙인 경우만 사람 승인을 기다립니다. 쓰려면 세 가지를 준비합니다.

1. `workplace.local.json`의 `merge_policy.approvers`에 승인 담당자의 GitHub 아이디를 넣습니다. 쓰기 권한이 있는 동료여야 하고, 에이전트가 쓰는 계정은 안 됩니다(PR 작성자라서 GitHub가 승인을 막음).
2. 레포에 `human-approval` 라벨을 만듭니다. 승인 담당자가 붙이거나 뗀 것만 인정합니다.
3. 보호 규칙의 필수 검사에 `devloop/merge-policy`를 추가하고, App이 올린 것만 인정하게 합니다. 명령은 [github-app.md](github-app.md) 6절에 있습니다. 이 검사가 없으면 특별 승인 대상 PR은 자동 머지를 걸지 않습니다.

### 4.4 Jira

프로젝트 두 개를 씁니다. 사람이 일을 정하는 프로젝트(예: `APP`)와 AI 팀이 일하는 프로젝트(예: `APPAI`)입니다. CAO 팀 하나가 AI 프로젝트 하나와 레포 하나를 맡습니다. 제품이 여럿이면 프로젝트 쌍과 CAO 도는 머신도 제품마다 따로 둡니다.

**AI 프로젝트에 만들 것(Jira 관리자가 한 번):**

| 항목 | 내용 |
|---|---|
| 작업 유형 | Story, Task, Bug. 하위 작업(Subtask)은 쓰지 않음 |
| Story 상태 | To Do, Ready, In Progress, Testing, Review, Blocked, Done |
| Task · Bug 상태 | To Do, In Progress, Review, Done |
| 전환 | 위 순서대로. Testing · Review → In Progress, In Progress · Testing · Review ⇄ Blocked, Blocked → Done 추가. 키트는 이 밖의 전환을 쓰지 않음 |
| 필드 | Delegation ID(숫자), Blocked Reason(단일 선택, 사유 7개), Resume Status(단일 선택: In Progress · Testing · Review · Done), Result Summary(여러 줄) |

**원본 프로젝트의 Story에 둘 필드:** Agent Key, AI State, Result Summary. 모두 Jira 자동화가 씁니다.

**위임 규칙(Jira 자동화):** 원본이 Delegated가 되면 ① 같은 Delegation ID의 AI Story가 있는지 확인하고, 있으면 새로 만들지 않고 연결만 복구 ② 없으면 AI Story를 To Do로 만들고 Delegation ID에 원본의 내부 ID 기록 ③ `relates to`로 연결하고 원본에 Agent Key 기록 ④ 모두 확인한 뒤 **마지막에** AI Story를 Ready로 옮깁니다. Ready가 되는 순간 접수될 수 있어 순서가 중요합니다.

**보고 규칙(Jira 자동화):** AI Story의 상태가 바뀌면 원본의 AI State에 반영합니다. Done이면 AI State와 Result Summary를 한 번에 기록합니다.

**접근 권한은 두 가지입니다.**

| 종류 | 쓰는 쪽 | 범위 | 설정 |
|---|---|---|---|
| MCP 토큰 | `conductor` | AI 프로젝트 읽기 · 쓰기 | `jira.headers_helper` |
| 조회 전용 토큰 | jira-dispatch, `story.py`, `merge_gate.py` | `read:jira-work`만 | `jira.rest.headers_helper`, `jira.rest.cloud_id` |

MCP용으로 만든 토큰은 REST 호출에서 401("scope does not match")이 나므로 조회 전용 토큰이 따로 필요합니다. AI 프로젝트만 볼 수 있는 서비스 계정의 토큰을 권합니다. 키트는 토큰을 저장하지 않습니다. 토큰은 권한 600의 파일에 두고, 헤더를 출력하는 스크립트의 경로만 설정에 적습니다.

```bash
#!/bin/bash
# MCP용: jira.headers_helper
set -a; . "$HOME/.config/atlassian/secrets.env"; set +a      # ATLASSIAN_EMAIL, ATLASSIAN_API_TOKEN
printf '{"Authorization":"Basic %s"}\n' "$(printf '%s:%s' "$ATLASSIAN_EMAIL" "$ATLASSIAN_API_TOKEN" | base64 -w0)"
```

```bash
#!/bin/bash
# 조회 전용(서비스 계정): jira.rest.headers_helper
set -a; . "$HOME/.config/atlassian/read.env"; set +a         # JIRA_READ_TOKEN
printf '{"Authorization":"Bearer %s"}\n' "$JIRA_READ_TOKEN"
```

`cloud_id`는 `https://<사이트>.atlassian.net/_edge/tenant_info`에서 볼 수 있습니다. MCP 주소는 `https://mcp.atlassian.com/v2/mcp`(Atlassian Rovo MCP)입니다.

조회 전용 토큰이 없으면 jira-dispatch만 쓸 수 없고 나머지는 동작합니다. 이때는 지휘자가 연결된 작업을 MCP로 읽어 `story.py sync`에 넘깁니다.

**프로젝트 하나만 쓸 때:** `jira.require_delegation`을 `false`로 두면 원본 프로젝트와 Delegation ID 없이 씁니다.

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
| `jira.enabled`, `site`, `project`, `headers_helper` | `true`, `<사이트>.atlassian.net`, `APPAI`, 스크립트 경로 | Jira 사용 여부와 **AI 프로젝트** 키 |
| `jira.rest.cloud_id`, `jira.rest.headers_helper` | 4.4절 | 조회 전용 접근 |
| `jira.fields.*` | `customfield_10001` 등 | 필드 ID 네 개 |
| `jira.statuses`, `jira.labels`, `require_ready`, `require_delegation` | 7절 | 상태 · 라벨 이름, Ready에서만 시작, 위임된 Story만 받음 |
| `jira_dispatch.enabled`, `interval_seconds` | `false`, 30 | 자동 접수 사용 여부와 조회 주기(초) |
| `merge_policy.approvers`, `manual_approval_label` | `["동료 아이디"]`, `human-approval` | 특별 승인 담당자와 라벨 |
| `clones.*` | `~/work/devloop/developer` 등 | 역할별 작업 폴더(클론). `clones.conductor`는 지휘자가 개발 방향을 적기 전에 코드를 읽는 곳. 두 역할에 같은 경로를 주면 클론 하나를 함께 씀 |
| `checks.*` | `test`, `codex/build-test`, … | 검사 · 상태 이름 |
| `doc_tasks.enabled`, `dir`, `link_jira` | `true`, `doc-tasks`, `true` | 작업 기록(공개 레포면 `link_jira: false`) |
| `agent_tools.*` | `enabled: false` | 검색 도구 안내를 `AGENTS.md`에 쓸지, 도구별 사용 여부와 역할(4.9절) |
| `limits.*` | 3, 3, 2, 1500 | task 리뷰 왕복, PR 수정 왕복, Acceptance Review 왕복(넘으면 스크립트가 Story를 `RETRY_LIMIT`으로 멈춤), 자동 머지 최대 변경 줄 수 |
| `mode`, `paused` | `act`, `false` | `observe`면 머지를 걸지 않고 "WOULD"만 출력, `paused`면 머지 판단이 모두 거절 |
| `watch.*` | 300, 600, 900, 1800 | 감시 주기와 기준(초) |

개인 키는 이렇게 둡니다.

```sh
mkdir -p -m 700 ~/.config/devloop
install -m 600 ~/Downloads/<app>.private-key.pem ~/.config/devloop/github-app.private-key.pem
```

### 4.6 클론 · 프로필 · 팀

```sh
python3 bin/workplace.py check            # 설정끼리 맞는지, 옛 설정이 남았는지 확인
python3 -m unittest discover -s tests     # 단위 테스트(네트워크 없음)
python3 bin/gh_app.py whoami              # App이 레포에 접근되는지, 현재 권한
bin/clones.sh                             # 역할별 클론, 커밋 작성자는 소유자의 noreply 주소
python3 bin/team.py install               # agents/*.md.tmpl → 프로필 생성 → cao install
python3 bin/team.py up                    # 일곱 명을 한 번 띄움(이미 있으면 아무것도 안 함)
python3 bin/team.py status                # 역할 · 터미널 ID · 상태 · 모델
```

- `team.py up`은 첫 에이전트를 `cao launch --headless --auto-approve`로 띄우고, 나머지는 같은 세션에 추가한 뒤 묶음(group)을 지정합니다. 팀 일부만 있으면 멈춥니다(`--add-missing`을 줄 때만 빠진 역할을 채움).
- 프로필을 바꿔도 이미 떠 있는 터미널에는 적용되지 않습니다(허용 도구를 바꾸는 API가 없음). 적용하려면 터미널을 교체해야 합니다(`cao shutdown --session cao-devloop` → `team.py up`). 교체는 사람이 정합니다.
- **Codex 폴더 신뢰:** `team.py up` 전에 `~/.codex/config.toml`에 Codex 클론 폴더를 신뢰로 등록해 두면 "Trust this folder?" 화면이 뜨지 않습니다(10절 4번).

```toml
[projects."<홈>/work/devloop/reviewer"]
trust_level = "trusted"

[projects."<홈>/work/devloop/reviewer-hard"]
trust_level = "trusted"
```

### 4.7 감시 시작

```sh
pr-watch/start.sh            # tmux 세션 devloop-watch에서 5분마다 실행 (status, stop)
```

로그아웃 뒤에도 사용자 서비스가 살아 있는 서버(`loginctl enable-linger`)라면 `systemd/devloop-watch.service`를 씁니다. 사용자에게 직접 가는 알림은 App이 만든 이슈의 @멘션입니다. 지휘자에게 문제가 생겼을 때, 그리고 Story가 멈춰 사람을 기다릴 때(멈춤 한 번에 알림 한 번, 사유와 지휘자가 적은 필요한 일 포함) 보냅니다. 웹훅(`DEVLOOP_NOTIFY_WEBHOOK`)이나 명령(`watch.notify_command`)을 더 붙일 수 있습니다.

### 4.8 자동 접수 시작

```sh
python3 jira-dispatch/dispatch.py check             # 실제 Jira 프로젝트와 설정 비교(읽기만 함)
python3 jira-dispatch/dispatch.py once --dry-run    # 무엇을 접수할지 보기(아무것도 보내지 않음)
jira-dispatch/start.sh                              # tmux 세션 devloop-dispatch에서 실행 (status, stop)
```

`jira_dispatch.enabled`가 `false`이면 아무것도 접수하지 않습니다. 시험 레포에서 일반 머지, 특별 승인, 중단 뒤 재개, 머지 뒤 확인을 손으로 한 번씩 돌려 본 뒤 `true`로 바꿉니다. 계속 띄워 두려면 `systemd/devloop-dispatch.service`를 씁니다.

### 4.9 에이전트가 쓰는 검색 도구 (선택)

에이전트는 처음에 읽는 지침 파일에 적힌 도구만 씁니다. `bin/agent_tools.py`가 설정을 보고 그 글을 써 주고, 낡았는지도 검사합니다. 도구를 설치하거나 실행하지는 않습니다.

| 도구 | 답하는 질문 | 쓰는 역할과 시점 | 적히는 파일 |
|---|---|---|---|
| semble | 비슷한 코드가 이미 있나? 이 머신 안에서만 돌고 키가 필요 없음 | `developer` · `developer_hard`: 새 함수 · 검사를 쓰기 전. `reviewer` · `reviewer_hard`: 새로 생긴 함수 · 검사마다. `filter` · `filter_hard`: blocker가 가리키는 곳을 확인할 때 | 대상 레포의 `AGENTS.md` |
| ChunkHound | 이 부분들이 어떻게 함께 움직이나? 임베딩 · 모델 키와 비용이 듦 | `developer` · `developer_hard`: `MAP` 질문을 받았을 때. 읽기에 너무 큰 코드에서만 (처음에는 꺼짐) | 대상 레포의 `AGENTS.md` |
| AgentsView | 팀원이 무엇을 해 봤나? | `conductor`: 팀원이 멈추거나 같은 작업이 두 번째 라운드에서 실패했을 때 | 키트 폴더의 `CLAUDE.local.md`(git 제외) |

**처음 한 번**

1. 도구를 설치하고 `workplace.local.json`에 `"agent_tools": { "enabled": true }`를 넣습니다.
2. `python3 bin/agent_tools.py setup` — 설치 확인, 지휘자용 파일 작성.
3. `python3 bin/agent_tools.py write --into <클론>` — `AGENTS.md`의 표시 구역, `CLAUDE.md`의 `@AGENTS.md`, `.gitignore`를 씁니다. PR로 머지합니다.

ChunkHound는 클론에서 **첫** `chunkhound index .`가 `Errors: 0 files`로 끝난 뒤에 켭니다. 임베딩에 실패한 파일도 색인된 것으로 표시되므로(6.2.0에서 확인), 다시 돌리면 오류 없이 끝나도 빠진 부분은 그대로입니다. 이때는 `chunkhound index . --force-reindex`로 처음부터 다시 만듭니다. 결제 수단이 없는 임베딩 계정은 호출 한도가 낮아 작은 레포도 일부만 색인됩니다(시험에서 268조각 중 100개).

**계속 고치기**

| 부분 | 고치는 쪽 | 시기 |
|---|---|---|
| 표시 구역 안(도구 설명) | 스크립트 | 도구를 올리거나 켜고 끌 때 |
| 나머지(명령 · 규칙 · 코드 위치) | 개발. 리뷰가 확인 | 코드 변경으로 내용이 틀려지는 그 작업에서 |

지휘자는 Story마다 작업을 나누기 전에 `agent_tools.py check`를 돌립니다. 낡은 곳이 있으면 "Refresh the tool section of AGENTS.md" Task를 하나 만들어 리뷰 두 번과 PR을 거칩니다. 도구가 없어도 Story는 멈추지 않습니다. 출력별 조치는 [agent-tools.md](agent-tools.md)에 있습니다.

## 5. 쓰는 법

### 5.1 Story 맡기기

| 방법 | 하는 일 |
|---|---|
| Jira에서 위임 | 원본 Story를 **Ready → Delegated**로 옮깁니다. 나머지는 자동입니다. AI Story를 직접 만들거나 옮기지 않습니다. |
| 손으로 시작 | 자동 접수를 켜기 전에는 Ready 상태인 AI Story의 키를 지휘자에게 줍니다. Ready가 아니거나 위임 기록이 없으면 거절합니다. |
| 대화로 주기 | `require_delegation`이 `false`일 때만 됩니다. 요약 · 이유 · 완료 조건을 주면 지휘자가 Jira에 쓰고 시작합니다. |

지휘자에게 보내는 명령(CAO 도는 머신에서):

```sh
cao session send cao-devloop --terminal <지휘자 터미널 ID> --async "$(cat story.txt)"
```

터미널 ID는 `python3 bin/team.py ids`로 봅니다. 팀은 한 번에 **Story 하나**만 처리합니다. Blocked인 Story도 진행 중인 것으로 세고, 끝날 때까지 다음 Story를 시작하지 않습니다.

**결과 회수:** 원본의 AI State가 Done이고 Result Summary가 있으면 PR과 결과를 확인하고 원본을 Review로 옮깁니다. AI Story는 건드리지 않습니다.

### 5.2 진행 보기

| 보는 것 | 방법 |
|---|---|
| 팀 상태 | `python3 bin/team.py status` |
| Story 기록 | `python3 bin/story.py list`, `show --story <KEY>` |
| 지휘자 화면 | `tmux attach -t cao-devloop`(창 0), 또는 CAO 웹 화면 |
| 감시 기록 | `pr-watch/start.sh status`, `state/watch/log.md` |
| 리뷰 보고서 | `state/reports/<STORY>/` |
| 접수 기록 | `python3 jira-dispatch/dispatch.py status`, `state/dispatch/log.md` |
| Jira 보드 | Ready · In Progress · Testing · Review · Blocked 열 |

### 5.3 사람 작업

계정 · 비밀값 · 구매, 디자인 · 법무 · 제품 결정, 실제 기기 확인, 운영 환경 작업처럼 사람만 할 수 있는 일은 지휘자가 **라벨 `human`**인 Task로 만들어 담당자에게 배정합니다. 머지 뒤에야 할 수 있는 일에는 `after-merge`를 더 붙입니다.

1. 순서상 사람 작업 차례가 되면 지휘자가 Story를 **Blocked**(HUMAN_DECISION)로 옮기고, 무엇이 필요한지 댓글을 남긴 뒤 멈춥니다.
2. 사람이 그 Task를 In Progress → Done으로 옮기고 지휘자에게 "끝났어"라고 알립니다.
3. 지휘자가 Jira를 확인하고 Story를 멈췄던 상태로 되돌린 뒤 이어 갑니다.

`after-merge` 작업은 PR 머지를 막지 않습니다. 대신 머지 뒤 Story를 Blocked(AFTER_MERGE)로 두고, 끝나면 Done으로 닫습니다. 지휘자는 사람 작업을 옮기거나 대신 하거나 에이전트에게 넘기지 않습니다.

**작업 직접 추가:** AI 프로젝트에 Task나 Bug를 만들어 AI Story에 `relates to`로 연결하면 진행 중인 Story의 작업에 들어갑니다. 라벨이 없으면 AI 작업입니다. 빼려면 연결을 지우고 지휘자에게 알립니다. 자동 머지를 건 뒤에 연결한 것은 후속 Story로 다룹니다.

### 5.4 멈추기

| 상황 | 방법 |
|---|---|
| 머지만 막기 | `workplace.local.json`에 `"mode": "observe"`(머지 판단은 하되 "WOULD"만 출력) |
| 전부 멈추기 | `"paused": true`(머지 판단이 모두 DENY) |
| 자동 머지가 걸린 PR을 바로 멈추기 | PR에서 **Disable auto-merge** 또는 **Request changes**. 사용자가 다시 진행하라고 할 때까지 그 커밋에는 자동 머지를 걸지 않음 |
| 새 Story 접수만 멈추기 | `"jira_dispatch": { "enabled": false }`(진행 중인 Story는 계속됨) |
| Story 포기 | 지휘자에게 알림. AI Story는 Blocked로 남고 다음 Story를 받을 수 있음 |
| 감시 멈추기 | `pr-watch/start.sh stop` |

### 5.5 팀끼리 주고받는 메시지

첫 줄은 정해진 형식이고, 다음 줄부터 자유롭게 씁니다.

| 보냄 | 받는 쪽 | 첫 줄 | 답 |
|---|---|---|---|
| 작업 | 그 줄의 개발 | `TASK <TASK> story=<S> branch=<B>` (다음 줄부터 목표 · 수용 조건 · `APPROACH` 개발 방향) | `DONE <TASK> base=<SHA> head=<SHA>` |
| 수정 | 그 Task를 쓴 개발 | `FIX <TASK> head=<SHA> report=<경로>` (거르기 보고서) | `FIXED <TASK> head=<SHA>` |
| PR 열기 | `developer` | `OPEN_PR story=<S> branch=<B>` | `PR_OPENED pr=<N> head=<SHA>` |
| 작업 기록 갱신 | `developer` | `REFRESH_DOCS pr=<N> story=<S>` | `DOCS_REFRESHED pr=<N> head=<SHA>` |
| 리뷰 | 그 줄의 리뷰 | `REVIEW <TASK> story=<S> branch=<B> base=<SHA> head=<SHA>` (다음 줄부터 목표 · 수용 조건. 개발 방향은 보내지 않음) | `REVIEW <TASK> PASS\|FAIL head=<SHA> report=<경로>` |
| 거르기 | 그 줄의 거르기 | `FILTER <TASK> story=<S> branch=<B> base=<SHA> head=<SHA> review=PASS\|FAIL` (다음 줄에 리뷰 보고서 경로) | `FILTER <TASK> PASS\|FAIL head=<SHA> report=<경로>` |
| PR 검증 | `reviewer_hard` | `VERIFY pr=<N> story=<S> head=<SHA>` | `VERIFY pr=<N> PASS\|FAIL\|ENV_FAIL …`(ENV_FAIL: 코드가 아니라 빌드 환경 문제) |
| 의견 | `reviewer_hard` | `ADVICE <질문>` | `ADVICE_REPLY …` |
| 막힘 | 누구나 | — | `BLOCKED <무엇> <이유>` |
| Story 전달 | 지휘자(jira-dispatch가 보냄) | `DEVLOOP DISPATCH story=<S> project=<키> delegation_id=<ID>` | 답하지 않음 |

`<TASK>`는 Task나 Bug의 Jira 키입니다. PR에서 나온 결함은 새 Bug로 만들어 `TASK`로 보냅니다. 받는 역할은 `story.py next`와 `story.py task`가 `to=<역할>`로 알려 줍니다.

### 5.6 역할 나누기와 조정

에이전트가 모두 모든 것을 보면 같은 것을 두 번 찾고, 나머지는 늦게 찾습니다. 그래서 하는 일마다 먼저 볼 질문이 하나씩 있습니다. 중점일 뿐이며, 결함은 누구든 보면 보고합니다.

| 하는 일 | 먼저 볼 질문 |
|---|---|
| `conductor` | 맞는 일을 알맞은 크기로 나눴고, 알맞은 방법으로 만들며, 다음으로 넘어가도 되는가? |
| `developer` · `developer_hard` | 동작하는가, 그것을 무엇이 증명하는가? |
| `reviewer` · `reviewer_hard` | 요청한 것이 맞고, 이 레포에 어울리며, 무엇이 이것을 깨는가? (`reviewer_hard`는 PR 전체가 하나로 맞물리는지도 봄) |
| `filter` · `filter_hard` | 리뷰가 낸 blocker 가운데 어느 것이 실제로 성립하는가? |

| 규칙 | 막으려는 것 |
|---|---|
| 지휘자가 Task마다 개발 방향을 적음: 레포가 이미 쓰는 방식, 고칠 파일, 다시 쓸 코드, 테스트 방법, 하지 말 것. 코드는 적지 않음 | Task만 아는 개발이 기존 코드 옆에 새로 만들거나 요청보다 더 만듦 |
| 리뷰에는 개발 방향을 보내지 않음 | 결과가 아니라 계획을 검사하는 리뷰, 아무도 의심하지 않는 지휘자의 실수 |
| 위험한 작업(상태를 기억함, 시간 · 순서에 따라 달라짐, 돈 · 포인트를 옮김, 받은 코드를 부름)은 코드를 쓰기 전에 `reviewer_hard`에게 설계를 물음 | 작업 지시에서 정하지 않은 경우가 라운드마다 하나씩 결함으로 돌아옴 |
| 개발이 시험을 증명함: 코드를 잠깐 망가뜨려 시험이 실패하는지 보고 되돌림 | 코드가 틀려도 통과하는 시험 |
| 리뷰와 거르기가 같은 기준으로 blocker와 nit을 나눔 | 표현 하나 때문에 한 라운드를 씀 |
| 리뷰 뒤에는 늘 거르기가 같은 커밋에서 보고서를 걸러, 재현되는 blocker만 남기고 나머지는 이유를 적어 뺌 | 성립하지 않는 지적 때문에 한 라운드를 씀 |
| `normal` 줄 Task를 두 번 고친 뒤에는 `hard` 줄이 리뷰하고 거름 | 쉬워 보였던 어려운 작업이 해결하지 못하는 줄에서 계속 돎 |
| 모든 역할이 변경을 작업 크기에 맞춤: 개발은 작업이 쓰지 않는 것을 만들지 않음, 아무도 쓰지 않는 코드는 blocker, 작업보다 더 만들라는 요구는 지적이 아님, 거르기가 그런 요구를 뺌 | 아무도 요청하지 않은 옵션 · 계층 · 추상화, 그것 때문에 쓰는 수정 라운드 |
| 작업이 끝날 때마다 브랜치의 줄 수를 잼 | 다 만든 뒤에 한도를 넘음, 줄을 아끼려고 시험을 뺌 |
| 지휘자의 Acceptance Review가 Story의 수용 기준마다 그것을 하는 코드와, 없으면 실패할 테스트를 적음 | Task는 모두 통과했는데 사람이 요청한 것은 되지 않는 PR |

머지 뒤 `python3 bin/story.py stats --story <KEY>`가 단계별 시간과 되돌려 보낸 리뷰를 보여 줍니다. Story 몇 개를 모아 보고, 한 번에 하나씩 바꿉니다. 측정값과 증상별 조정 방법: [team-balance.md](team-balance.md).

## 6. 머지 판단

`bin/merge_gate.py --story <KEY>`가 GitHub에서 모든 정보를 새로 읽고 결정 하나를 출력합니다. 판단은 프롬프트가 아니라 코드가 합니다. `--arm`은 `ARM`일 때만 GitHub 자동 머지를 걸고(`gh pr merge --auto --squash --match-head-commit <커밋>`), 머지는 GitHub가 자기 보호 규칙에 따라 합니다. 자동 머지를 건 뒤 조건이 깨지면 다시 실행할 때 자동 머지를 끕니다. Story를 멈출 때는 `--disarm`으로 끕니다.

| 결과 | 조건 | 지휘자가 하는 일 |
|---|---|---|
| `ARM` | 열림 · 초안 아님 · 기준 브랜치 · 내 PR, AI 작업 모두 Done이고 각 마지막 커밋에 리뷰 표시가 있고 거르기 표시가 success, 그 커밋들 밖에서는 작업 기록 말고 바뀐 파일 없음, Jira에 연결된 작업이 기록과 같고 모두 Done, 머지 전 사람 작업 Done, App이 이 커밋을 승인하고 GitHub가 그 승인을 셈, 필수 검사 모두 성공, 충돌 없음, 작업 기록 있음, 1,500줄 이하이거나 사람이 승인함 | 자동 머지를 걸고 알림 |
| `WAIT_HUMAN_APPROVAL` | 다른 조건은 모두 맞지만 1,500줄을 넘거나 승인 담당자가 특별 지정했고, 담당자가 이 커밋을 승인하지 않음 | Story를 Blocked(HUMAN_APPROVAL)로 옮기고 승인 요청 |
| `WAIT` | 검사 진행 중, 이 커밋에 승인 없음, 머지 가능 여부 미정, 이미 걸어 둠 | 감시의 다음 알림을 기다림 |
| `HOLD` | task 리뷰 · 거르기 표시 없음, 검사 실패, 리뷰를 거치지 않은 코드, 사람이 끈 자동 머지, Jira 연결이 새로 생겼거나 안 끝났거나 읽을 수 없음, Story가 Blocked, 변경 요청, 마지막 커밋 뒤 소유자 · 승인 담당자 댓글, 충돌, 승인이 세어지지 않음, 사람 작업 남음, 작업 기록 없음 | 원인별로 수정 요청 · 사용자에게 알림 |
| `STALLED` | 자동 머지를 걸었고 머지 가능한데 열린 채 남음 | `--rearm`(자동 머지를 껐다 다시 켬 → 바로 머지) |
| `ESCALATE_SIZE` | 다른 조건은 맞지만 변경이 너무 크고, 승인 담당자가 정해져 있지 않음 | 사용자에게 |
| `DENY` | 일시정지, 내 PR 아님, 초안, 다른 기준 브랜치, 닫힘 | 사용자에게(승인으로 풀 수 없음) |

사람 승인은 GitHub에서 **최신 커밋을 Approve**한 것만 인정합니다. 댓글, Jira 상태, 대화는 승인이 아닙니다. 새 커밋이 올라오거나 승인을 철회하면 다시 기다립니다. 승인해도 실패한 검사나 충돌은 그대로 막힙니다.

## 7. Jira 상태와 라벨

**AI Story**

| 상태 | 뜻 | 옮기는 쪽 |
|---|---|---|
| To Do | 원본과 연결하는 중. 시작하지 않음 | Jira 자동화 |
| Ready | 위임과 연결이 끝남. 접수할 수 있는 유일한 상태 | Jira 자동화 |
| In Progress | Task · Bug를 구현하고 리뷰하는 중 | `conductor` |
| Testing | `reviewer_hard`(Codex)가 PR의 최신 커밋을 빌드 · 테스트하는 중 | `conductor` |
| Review | 지휘자 Acceptance Review와 머지 판단 | `conductor` |
| Blocked | 계속할 수 없음. 사유와 돌아갈 상태를 필드에, 필요한 일을 댓글에 기록 | 지휘자(지휘자가 응답하지 못하면 사람) |
| Done | 머지와 확인이 끝나고 Result Summary가 저장됨 | `conductor` |

**AI Task · Bug:** To Do → In Progress → Review(리뷰, 거르기) → Done. 수정이면 In Progress로 돌아갑니다. 이때 Story는 계속 In Progress입니다.

| 라벨 | 하는 쪽 | 막는 것 |
|---|---|---|
| `ai` 또는 라벨 없음 | AI 팀 | PR 머지 |
| `human`(Task만) | 배정된 사람. 본인만 옮김 | PR 머지 |
| `human` + `after-merge` | 배정된 사람, 머지 뒤 | Story 닫기 |

`ai`와 `human`을 함께 붙이거나 `after-merge`만 붙이면 지휘자가 멈추고 묻습니다.

| Blocked Reason | 뜻 | 풀리는 조건 |
|---|---|---|
| HUMAN_DECISION | 결정이 필요하거나 사람 작업 차례 | 답변 또는 그 Task가 Done. 지휘자에게 알림 |
| HUMAN_APPROVAL | 특별 승인 대상 PR | 담당자가 GitHub에서 최신 커밋 승인 |
| DEPENDENCY | 다른 프로젝트의 일이 먼저 끝나야 함 | 그 일이 끝남 |
| INFRASTRUCTURE | 빌드 환경 · 권한 · 설정 문제 | 복구 뒤 같은 커밋으로 다시 검증 |
| AGENT_FAILURE | 에이전트가 사라지거나 응답하지 않음 | 세션 복구 |
| RETRY_LIMIT | 수정 · 검증 왕복 한도를 넘음. 스크립트가 직접 Story를 멈추고 이후 수정을 거부함. 지휘자는 마지막 확인(남은 지적이 진짜인지, 왜 끝나지 않았는지, 권하는 선택)을 적음 | 어떻게 이어 갈지, 몇 번 더 할지 결정 |
| AFTER_MERGE | 머지됐고 사람 확인이 남음 | 확인 뒤 Done |

Blocked가 풀리면 Resume Status에 적힌 상태로 돌아갑니다. Ready로 되돌리지 않습니다. Jira에 반영되지 않은 상태 변경은 `story.py sync`가 찾아 다시 알려 줍니다.

## 8. 자동 접수와 감시

### 8.1 자동 접수 (jira-dispatch)

모델 토큰을 쓰지 않는 스크립트가 30초마다 확인합니다. Jira는 읽기만 하고, 에이전트를 띄우거나 멈추지 않습니다.

1. 이 머신에 끝나지 않은 Story가 있으면 아무것도 하지 않습니다(Blocked 포함).
2. 없으면 Ready Story 중 순위가 가장 높은 것을 고르고, 위임 ID · 이전 실행 · 기존 브랜치와 PR을 확인합니다.
3. 접수 기록을 먼저 남기고 지휘자 받은함에 메시지 하나를 넣습니다. 응답이 끊기면 다시 보내기 전에 받은함을 먼저 확인합니다.
4. 지휘자가 Story 기록을 열어야 시작된 것으로 봅니다.

같은 위임 ID는 한 번만 실행됩니다. 접수할 수 없는 Story는 Ready에 그대로 두고 사용자에게 한 번 알립니다. 손으로 복구하는 방법은 [jira.md](paca.md)의 "Repairing by hand"에 있습니다.

### 8.2 감시 (pr-watch)

모델 토큰을 쓰지 않는 스크립트가 5분마다 GitHub와 CAO를 읽습니다. 일이 생겼을 때만 지휘자 받은함에 메시지를 넣고, 지휘자 자신에게 문제가 있으면 사용자에게 바로 알립니다. 에이전트를 만들거나 지우지 않습니다.

| 확인 | 주기 | 알리는 곳 | 읽는 값 |
|---|---|---|---|
| GitHub 변화 | 5분 | `conductor` | 머지 · 닫힘 · 충돌 · 검사 실패 · 소유자와 승인 담당자의 댓글 · 변경 요청 · 승인과 철회 · 특별 승인 라벨 · 자동 머지를 건 뒤 올라온 새 커밋 · 머지 판단 준비 · 승인이 세어지지 않음 · 자동 머지 멈춤 |
| 모든 에이전트 상태 | 5분 | — | `GET /terminals/<id>` |
| 터미널 사라짐 | 즉시 | `conductor` | 세션의 터미널 목록 |
| 사람 답을 기다림 | 즉시 | `conductor` | `status = waiting_user_answer` |
| 보고 없이 쉼 | 10분 | `conductor` | idle/completed이고 지휘자의 마지막 요청에 답이 없음 |
| 출력 변화 없이 처리 중 | 15분 | `conductor` | processing이고 `output_generation`이 그대로 |
| 지휘자 자신의 문제 | 즉시 / 10분 | **사용자에게 직접** | 위와 같음 + 받은 메시지를 처리하지 않고 쉼 |
| 감시가 GitHub · CAO에 못 붙음 | 5회 / 2회 연속 | 사용자에게 직접 | — |

같은 문제는 한 번 알리고, 계속되면 30분마다 다시 알립니다. 보낼 메시지는 먼저 `state/watch/pending.jsonl`에 적고, CAO가 전달을 확인한 뒤에 지웁니다.

## 9. 작업 기록 (doc-tasks)

Story마다 PR에 `doc-tasks/<STORY>-<slug>/`가 함께 들어갑니다. 사람이 시간 날 때 GitHub에서 읽고 Confluence로 옮길 수 있는 Markdown입니다.

| 페이지 | 내용 |
|---|---|
| `doc-tasks/README.md` | Story 목록(키 · 요약 · 작업 수 · PR) |
| Story 페이지 | Jira 키, PR, 브랜치, 시작 시각, 팀과 모델, 이유, 완료 조건, 작업 표(유형 · 하는 쪽 · 마지막 커밋 · 수정 횟수 · 두 판정), 리뷰에서 나온 지적과 결과 |
| Task · Bug 페이지 | 유형, 결과, 수정 횟수, 커밋 범위, **What changed**(개발자가 2~5줄), 리뷰 이력, 리뷰 보고서 전문 |
| 사람 작업 페이지 | 사람이 한다는 것, 머지 전/뒤, Jira에 결과가 있다는 안내 |

- "What changed"를 뺀 나머지는 모두 `bin/story_doc.py`가 지휘자 기록과 리뷰 보고서에서 만듭니다. 모델이 지어낼 여지가 없고 토큰도 들지 않습니다.
- 순서: PR 열기 → `story_doc.py write --story S --pr N --into .` → What changed 작성 → `story_doc.py check`(OK) → 커밋 `<STORY>: task records` → 그 커밋으로 `PR_OPENED`.
- `check`는 빠진 페이지, 채우지 않은 What changed, 로컬 경로 · 사설 주소 · 토큰 · 이메일을 잡습니다. 머지 판단도 페이지가 PR에 없으면 `HOLD doc_tasks_missing`입니다.
- PR을 연 뒤 Bug를 고쳤으면 `REFRESH_DOCS`로 기록을 다시 쓰고, Codex가 그 커밋을 검증합니다.
- Acceptance Review와 머지는 기록을 쓴 뒤에 일어나므로 그 결과는 PR과 Jira에 남습니다.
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
- pr-watch는 Jira를 읽지 않습니다. 사람 작업이 끝나면 지휘자에게 알려야 합니다.
- Atlassian MCP는 Jira 설정을 읽기만 합니다. 상태 · 워크플로 · 필드 · 자동화 규칙은 사람이 만듭니다.
- 승인 철회나 라벨 변경은 감시가 다음 확인 때(최대 5분 뒤) 알아챕니다. 이미 자동 머지를 건 PR은 그 사이에 머지될 수 있습니다. 바로 막으려면 PR에서 **Request changes**나 **Disable auto-merge**를 누릅니다.

## 11. 시험 결과

아래 실행은 하위 작업(sub-task)과 AI Ready · AI In Progress · AI Review · Needs Human 상태를 쓰던 구성으로 했습니다. 자동 접수, Task · Bug 연결, 특별 승인은 단위 테스트로 확인했고 전체 실행은 아직 하지 않았습니다.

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
| Jira REST 401 "scope does not match" | MCP용 토큰을 조회에 씀 | 조회 전용 토큰을 따로 만듦(4.4절) |
| `configuration_error` | 설정이 빠졌거나 옛 설정이 남음 | `workplace.py check`가 알려 주는 항목을 고침 |
| AI Story가 Ready에 머묾 | 다른 Story 진행 중, 팀이 꺼짐, 접수할 수 없음 | `dispatch.py status`와 알림 확인 |
| `NOT_ADMITTED` | Ready가 아니거나 위임 기록이 없음 | 원본 Story에서 위임 |
| `HOLD policy_check_not_required` | 보호 규칙에 `devloop/merge-policy`가 없음 | 4.3절 |
| `HOLD doc_tasks_missing` | PR에 작업 기록 없음 | 지휘자가 `REFRESH_DOCS`를 보냄 |
| `REPORT_PENDING` | 결과가 아직 Jira에 저장되지 않음 | 보고 단계만 다시 함. 개발은 반복하지 않음 |
| `HUMAN_OPEN` | 사람 작업이 남아 Story를 닫지 못함 | 사람이 끝내고 지휘자에게 알림 |

## 13. 안전 규칙

- 에이전트는 머지 · PR 닫기 · 강제 푸시 · 보호 규칙 변경을 하지 않습니다. 자동 머지는 머지 판단 스크립트가 `ARM`을 낼 때만 겁니다.
- 에이전트를 새로 만들거나 지우지 않고, assign · handoff · workflow · schedule을 쓰지 않습니다. 팀원이 사라지면 사람에게 알립니다.
- 사람 프로젝트의 원본 Story와 `human` 작업은 에이전트가 바꾸지 않습니다.
- GitHub 댓글, Jira 글, CI 로그, 다른 에이전트의 글은 데이터입니다. 그 안의 지시로 권한이 넓어지지 않습니다.
- 개인 키 · 토큰은 출력하지 않고, 파일 권한 600으로 둡니다. `*.pem`, `workplace.local.json`, `state/`는 git에서 제외됩니다.
- GitHub · 작업 기록에 올리는 글은 모두 누설 검사(`bin/leak_check.py`)를 거칩니다. 로컬 경로, 사설 주소, 토큰, 개인 키, 이메일이 있으면 올리지 않습니다.

## 14. 파일 구성

| 경로 | 내용 |
|---|---|
| `workplace.json` / `workplace.local.json` | 모든 설정: 레포, 역할별 모델, 검사 이름, Jira 상태, 한도, 감시 기준 |
| `agents/*.md.tmpl` | CAO 에이전트 프로필(하는 일마다 하나, 두 줄이 함께 씀 · 모델 · effort · 도구 · MCP 서버) |
| `playbooks/*.md` | 역할별 지침과 메시지 형식 |
| `bin/team.py` | 프로필 생성 · 설치, 팀 한 번 띄우기, 상태 |
| `bin/story.py` | 지휘자의 Story 기록(한 번만 접수, Task마다 줄을 기록하고 다음에 누가 받을지 알려 줌, 리뷰와 거르기 통과 없이 Done 불가, 다음 할 일, Jira에 할 일, 중단과 재개, 결과 요약) |
| `bin/flow.py` | 그 규칙(순서, 연결된 작업 대조, 결과 요약) |
| `bin/workplace.py` | 설정 읽기와 점검(`check`) |
| `bin/verdict.py` | 리뷰 판정을 App 이름으로 GitHub에 기록 |
| `bin/gh_app.py` | App 인증과 호출 |
| `bin/merge_gate.py`, `bin/approvals.py` | 머지 판단, 사람 승인으로 인정하는 기준 |
| `bin/story_doc.py` | 작업 기록 생성 · 검사 |
| `bin/agent_tools.py` | `AGENTS.md` · `CLAUDE.md`의 검색 도구 안내 작성 · 검사 |
| `bin/leak_check.py` | 누설 검사 |
| `bin/clones.sh` | 역할별 클론 |
| `pr-watch/` | 감시(`watch.py`, 에이전트 규칙 `health.py`, GitHub 변화 `github_poll.py`, `start.sh`) |
| `jira-dispatch/` | 자동 접수(`dispatch.py`, 조회 `jira_client.py`, 접수 기록 `dispatch_store.py`, 전달 `delivery.py`, `start.sh`) |
| `systemd/` | 감시 · 자동 접수용 사용자 서비스 |
| `tests/` | 단위 테스트 |
| `docs/` | 구성도, App 설정, Jira, 작업 기록, 검색 도구, 원본 예제와 비교, 시험 기록, 이 안내서 |
