# 키트 안내서: AI 팀과 함께 일하기

이 키트는 AI 에이전트 일곱 명으로 된 개발 팀입니다.
팀에 맡기는 일 하나를 Story라고 합니다.
사람이 Story를 부탁하면 팀이 코드를 쓰고, 검토하고, 테스트합니다.
머지는 GitHub가 합니다. 결과는 그 Story에 댓글로 돌아옵니다.

사람과 팀은 보드 하나를 같이 씁니다. 보드는 [Paca](https://github.com/Paca-AI/paca)의 프로젝트입니다.
사람은 무엇을 만들지 정하고 팀의 질문에 답합니다. 원하면 언제든 Story를 넘겨받습니다.

**실제 Paca 보드에서 Story 두 개를 Todo부터 머지까지 진행해 봤습니다.**
그때 쓴 것은 코드를 정리하기 전의 키트(커밋 274e7ce까지)입니다.
지금 코드는 대역으로만 테스트했습니다. 설치해서 실제 Paca, 실제 CAO와 함께 돌려 본 적은 아직 없습니다.
Paca 화면에 대한 설명은 Paca v0.24.0의 소스와 문서를 읽고 쓴 것이고, 직접 눌러 보지는 않았습니다.
해 본 것과 아직 해 보지 못한 것은 [paca.md의 표](paca.md#what-was-tried-on-a-real-paca-and-what-was-not)에 적혀 있습니다.

이 레포는 [jedikim/cao-devloop-kit](https://github.com/jedikim/cao-devloop-kit)의 포크이고, Paca 보드에서만 동작합니다.
원래 키트는 [CAO](https://github.com/awslabs/cli-agent-orchestrator)(CLI Agent Orchestrator)의 예제
[`examples/showcases/super-agent`](https://github.com/awslabs/cli-agent-orchestrator/tree/main/examples/showcases/super-agent)를
바탕으로 만들었습니다. 무엇이 다른지는 [compared-with-super-agent.md](compared-with-super-agent.md)에 있습니다.
CAO는 에이전트를 띄우고 서로 메시지를 주고받게 하는 프로그램입니다.

## Epic, Story, Task, Bug

보드의 작업에는 유형이 있습니다. 위아래 순서는 이렇습니다.

- **Epic**: 여러 Story를 묶는 큰 목표. 예: "회원 관리를 새로 만든다"
  - **Story**: 끝나면 쓸 수 있는 결과 하나. 예: "회원이 비밀번호를 스스로 다시 정할 수 있다"
    - **Task**: Story를 이루는 일 한 조각. 예: "재설정 링크를 메일로 보낸다"
    - **Bug**: Story를 진행하는 동안 찾은, 고쳐야 할 잘못. 예: "만료된 링크가 그대로 열린다". Task와 나란히 있습니다.

이 팀은 이렇게 씁니다.

- **Story**는 사람이 팀에 맡기는 단위입니다. Story 하나는 PR(풀 리퀘스트) 하나가 됩니다.
- **Task와 Bug**는 지휘자가 Story 아래에 만듭니다. [사람이 더할 수도](#story-안에서-내-일-하기) 있습니다. 이 안내서에서 말하는 하위 작업(subtask)이 바로 이 둘입니다.
- **Epic**은 쓰지 않습니다. 큰 일은 Story 여러 개로 나누고 [**Blocks**로 연결](#차례)합니다.
- 이미 끝난 일에서 버그를 찾았다면 Bug가 아니라 **Story**로 맡깁니다.

이것은 이 팀의 규칙입니다. Paca 자체는 이렇게 엄격하지 않습니다.

## 누가 무엇을 하나

사람은 Story를 부탁하고, 초안을 승인하고, 질문에 답합니다. 자기에게 배정된 작업도 합니다.
에이전트는 다음과 같습니다.

| Paca에 보이는 이름 | 역할 | 하는 일 |
|---|---|---|
| `devloop-conductor` | 지휘자 | 사람과 이야기합니다. Story를 하위 작업으로 나누어 맡기고, 완성된 PR이 Story의 기준에 맞는지 확인합니다 |
| `devloop-developer` | 개발자 | 코드를 쓰고 고칩니다 |
| `devloop-developer-hard` | 개발자 | 어려운 작업의 코드를 쓰고 고칩니다 |
| `devloop-reviewer` | 리뷰어 | 커밋마다 코드를 검토합니다 |
| `devloop-reviewer-hard` | 리뷰어 | 어려운 작업의 커밋을 검토합니다. PR의 빌드와 테스트도 합니다 |
| `devloop-filter` | 필터 | 리뷰어의 지적을 하나씩 확인해서 맞는 것만 남깁니다 |
| `devloop-filter-hard` | 필터 | 어려운 작업에서 리뷰어의 지적을 하나씩 확인해서 맞는 것만 남깁니다 |
| `devloop-analyst` | Analyst | 사람과 생각을 다듬고 초안을 씁니다. 팀의 일곱 명에 들지 않으며, 없을 수도 있습니다 |

이름 앞의 `devloop`은 설정 `team.name`의 기본값입니다. Analyst의 계정도 `<team>-analyst`라는 이름을 씁니다. `bin/devloop workplace names`가 이 이름들을 보여 줍니다.

어떤 작업을 이름에 `-hard`가 붙은 에이전트에게 맡길지는 지휘자가 정합니다.
팀의 일곱 명 가운데 지휘자가 아닌 여섯은 보드를 읽지도 바꾸지도 않습니다. 보드에는 담당자(assignee)로만 나타납니다.

팀 옆에서 프로그램 두 개가 돕습니다.

- `devloop-paca-receiver`는 다음에 할 Story와 사람의 답을 지휘자에게 알려 줍니다.
  사람이 Story를 넘겨받거나, 멈추거나, 다시 진행시킨 것과 머지한 뒤에 할 일을 마친 것도 알려 줍니다.
  보드에서는 [승인받은 Analyst의 초안](#초안-승인하기)을 Todo로 옮기고, 지휘자를 담당자로 넣고, 댓글을 남깁니다.
  댓글로 시작해 달라고 한 초안을 시작하지 못하면, 누가 쓴 초안이든 그 이유를 댓글로 알려 줍니다.
- `devloop-pr-watch`는 GitHub와 에이전트를 지켜봅니다. 일이 생기면 지휘자를 깨우거나 사람에게 알림을 보냅니다.
  보드는 바꾸지 않습니다.

Analyst 역할을 하는 에이전트를 Paca에 따로 둘 수도 있습니다.
Paca의 채팅에서 막연한 생각을 함께 다듬고 초안을 쓰지만, 코드는 쓰지 않습니다([paca-analyst.md](paca-analyst.md)).
설치한 사람이 [코드 자동 업데이트](paca-analyst.md#keep-its-code-at-the-newest-commit)를 켜 두었다면, Analyst는 메시지를 받을 때마다 최신 코드를 받아 온 뒤에 답합니다.
업데이트하지 못했을 때는 코드가 오래되었을 수 있다는 것과 어느 커밋의 코드인지를 먼저 알려 줍니다.
코드 자동 업데이트를 켠 컴퓨터에 semble도 있다면, Analyst는 도구 `search_code` 하나로 semble 검색을 쓸 수 있습니다([코드 검색](paca-analyst.md#search-its-code)). 이 도구는 코드를 읽기만 합니다.
이 키트의 규칙과 Story 형식을 받은 Analyst라면, 코드를 읽고 쓴 초안에는 어느 커밋을 읽었는지가 `Code that was read`에 적힙니다. 알 수 없으면 `unknown`이라고 적힙니다.

**알림은 한 사람에게 갑니다.** 설정 `owner_login`에 GitHub 아이디가 적힌 사람입니다. 그 사람이 아니라면 보드를 직접 봐야 합니다.

**알림은 기본으로 GitHub 이슈로만 옵니다.** Slack에서도 받으려면 이렇게 합니다.

1. Slack에서 앱을 만들고 **Incoming Webhooks**를 켠 다음, 알림을 받을 채널의 웹훅을 추가하고 그 주소를 복사합니다. 주소를 아는 사람은 누구나 그 채널에 글을 쓸 수 있으므로 비밀로 다룹니다.
2. 그 주소만 적은 파일을 만들고 권한을 600으로 합니다.
3. `workplace.local.toml`의 `watch.notify_webhook_file`에 그 파일의 경로를 적습니다. 프로그램을 다시 시작하지 않아도 됩니다.
4. `bin/devloop pr_watch test-notify`를 실행합니다. 시험 알림을 보내고, GitHub와 Slack이 각각 알림을 받았는지 보여 줍니다. 이때 생긴 GitHub 이슈는 닫으면 됩니다.

파일이 없거나, 비어 있거나, 다른 사람도 읽을 수 있으면 `bin/devloop check`가 `FILE` 줄로 알려 줍니다. 명령까지 적힌 순서는 [paca.md](paca.md#alerts-in-slack-too)에 있습니다.

**지휘자와는 채팅으로 이야기합니다.** 이 안내서에서 채팅은 지휘자의 창에서 나누는 대화를 말합니다.
팀이 돌아가는 컴퓨터에서 `tmux attach -t cao-devloop`를 실행하면 0번 창이 지휘자의 창입니다. CAO의 웹 화면에서도 열 수 있습니다.
세션 이름은 설정 `team.name`에서 나옵니다. 바꾸지 않았다면 그 값은 `devloop`입니다. 팀의 모든 이름은 `bin/devloop workplace names`가 보여 줍니다.
팀을 하나 더 만들 때는 키트와 팀 이름이 따로 있어야 합니다. 순서는 [paca.md](paca.md#a-new-team)에 있습니다.

## Story 부탁하기

채팅으로 말하거나 보드에 직접 만듭니다. 둘 중 하나만 하면 됩니다.

### 채팅으로

지휘자에게 원하는 것을 말합니다. 지휘자가 Story를 쓰면, 그 Story는 [차례](#차례)를 기다렸다가 시작됩니다.
요청이 너무 막연하면 지휘자는 되묻고 초안을 씁니다. 초안은 [승인](#초안-승인하기)해야 시작됩니다.

### 보드에서

1. 새 작업을 만들고 유형을 **Story**로 고릅니다. 고르지 않으면 Paca가 Task로 만듭니다.
   키트는 Story만 시작합니다. Task와 Bug는 [Story를 이루는 조각](#epic-story-task-bug)이기 때문입니다.
   Task를 `devloop-conductor`에게 배정하면 아무것도 시작되지 않고 알림도 오지 않습니다. 이때는 유형만 Story로 바꾸면 됩니다.
2. 제목과 본문을 씁니다. 형식은 아래에 있습니다.
3. 상태를 **Todo**나 **Backlog**로 둡니다.
4. 먼저 끝나야 할 다른 Story가 있으면 [둘을 연결](#차례)하는 일부터 합니다.
   그다음 담당자로 `devloop-conductor`(지휘자)를 넣습니다. 사람은 넣지 않습니다.

더 할 일은 없습니다. 차례가 되면 팀이 시작합니다.
사람도 담당자로 들어 있는 경우처럼 시작할 수 없을 때는, `owner_login`에 적힌 사람이 이유가 담긴 알림을 받습니다.
해결될 때까지 `watch.remind_seconds`(기본 한 시간)마다 다시 옵니다.
유형이 Story가 아니면 알림도 없습니다.

### 본문 형식

제목에는 Story가 끝나면 무엇이 생기는지를 한 줄로 씁니다.
본문은 세 부분으로 나눕니다. 세 부분의 제목은 영어 그대로 둡니다.

```markdown
## Goal
회원이 비밀번호를 잊어도 스스로 다시 정할 수 있어야 합니다. 지금은 운영자가 하나씩 바꿔 줍니다.

## Acceptance criteria
- 로그인 화면에서 이메일을 넣으면 재설정 링크가 담긴 메일이 옵니다.
- 한 시간이 지난 링크를 열면 만료되었다는 안내가 나옵니다.

## Out of scope
문자 메시지로 본인을 확인하는 기능은 만들지 않습니다.
```

- `Acceptance criteria`에는 목록만 씁니다. 한 항목에는 확인할 수 있는 결과를 하나씩 적습니다.
- Story 하나는 PR 하나가 됩니다. 일이 크면 Story를 여러 개로 나눕니다.
- 꼭 필요한 것이 빠졌으면 지휘자가 질문합니다. 자세한 형식은 [story-format.md](../agents/analyst/story-format.md)에 있습니다.

### 차례

팀은 한 번에 Story 하나만 진행합니다. 멈춘 Story도 자리를 지키므로, 그동안 다음 Story는 기다립니다.
기다리는 Story 가운데 중요도(importance)가 가장 높은 것이 먼저입니다. 중요도가 같으면 번호가 작은 것이 먼저입니다.

어떤 Story가 다른 Story보다 먼저 끝나야 한다면 둘을 연결합니다.

1. 먼저 할 Story를 엽니다.
2. **Linked Tasks**에서 **Add link**를 누릅니다.
3. 관계는 **Blocks**로 고르고, 나중에 할 Story를 고릅니다.

나중 Story는 먼저 할 Story가 Done이 될 때까지 기다립니다. 본문에 글로만 적은 순서는 지켜지지 않습니다.

### Story를 시작하기 전에 세션을 비웁니다

앞 Story의 내용이 다음 Story에 섞이지 않도록, 다음 Story를 시작하기 직전에 에이전트 일곱 명의 세션을 모두 비웁니다.
`devloop-paca-receiver`가 이 일을 합니다. 앞 Story가 완전히 끝나고, 일하는 에이전트도 기다리는 메시지나 질문도 없을 때만 비웁니다.

- **남는 것.** 비우기 전에 지휘자가 저장합니다. 앞으로 할 일의 계획은 보드에 초안으로 남깁니다.
  "항상 이렇게 해 주세요" 같은 부탁은 팀이 돌아가는 컴퓨터의 메모 파일에 적어 두고, 다음 Story를 시작할 때 다시 읽습니다.
- **채팅으로 부탁한 Story도 똑같습니다.** 차례가 되고 세션을 비운 다음에 시작됩니다.
- **이번에는 비우지 않으려면** 지휘자에게 "지금은 비우지 마세요"라고 말합니다. 바로 다음 Story 하나에만 적용됩니다.
  비우기가 시작되기 전에 말해야 합니다. 이미 비우는 중이면 남은 세션도 비워질 수 있습니다.
- Story가 곧 시작될 때는 에이전트의 창에 쓰다 만 글을 남겨 두지 마세요. 세션을 비우는 명령과 함께 전송됩니다.

자세한 내용은 [paca.md](paca.md#the-sessions-are-cleared-before-each-story)에 있습니다.

## 초안 승인하기

초안은 **Refinement** 상태이고 담당자가 없는 Story입니다.
요청이 막연할 때, 또는 진행 중인 Story의 범위를 벗어난 일을 찾았을 때 지휘자가 씁니다.
Analyst가 쓰는 것도 모두 초안입니다.

초안은 사람이 승인할 때까지 기다립니다. 승인하는 방법은 두 가지입니다.

- **채팅으로:** 지휘자에게 초안의 키를 말하고 시작하라고 합니다. 예: "DEV-12 시작해 주세요."
- **보드에서:** 초안의 상태를 **Todo**로 바꾸고 담당자로 `devloop-conductor`(지휘자)를 넣습니다.

Analyst가 쓴 초안에는 세 번째 방법이 있습니다. 설치한 사람이 [Analyst의 도구](paca-analyst.md#let-it-start-a-draft-that-you-approve)를 연결해 둔 경우입니다.

- **Analyst와의 채팅으로:** Analyst에게 초안의 키를 말하고 시작하라고 합니다.
  그러면 `devloop-paca-receiver`가 초안을 확인해 Todo로 옮기고 지휘자를 담당자로 넣습니다. Story에는 Analyst가 승인을 전했다는 댓글이 남습니다.
  댓글에는 Story가 Todo에서 차례를 기다린다는 말도 있습니다. 팀은 열린 Story가 없고 세션을 비운 다음에 시작하며, 비우는 데 몇 분이 걸립니다.
  댓글 쓰기가 실패해도 Story는 시작된 상태입니다.

네 번째 방법도 Analyst가 쓴 초안에만 있습니다. Analyst의 도구와 비밀 값은 없어도 됩니다.
설정 `paca.accounts.analyst`와 [웹훅](paca-webhook-plugin.md)이 필요합니다. `paca.accounts.analyst`가 비어 있으면 이 방법은 없습니다.

- **초안에 댓글로:** 프로젝트에 있는 사람이 초안에 댓글을 답니다. 댓글 전체가 다음 중 하나여야 합니다.
  - `시작`, `시작해`, `시작해줘`, `시작해 주세요`, `진행해`, `진행해줘`, `진행해 주세요`
  - `start`, `start it`, `start this`, `start this draft`, `start this story`, `/start`

  그러면 `devloop-paca-receiver`가 위와 똑같이 초안을 확인하고 시작합니다. Story에는 어느 댓글로 시작했고 누가 썼는지 적은 댓글이 남습니다.
  다른 Story를 위해 세션을 비우는 중이어도 기다리지 않고 바로 처리합니다.

댓글을 쓸 때는 다음을 알아 두세요.

- 띄어쓰기와 대소문자는 상관없습니다. 맨 앞에 편집기 메뉴에서 고른 멘션 하나를 넣어도 되고, 끝에 `.` `!` `…` `。` `！`를 붙여도 됩니다.
- 물음표를 붙이거나, 더 긴 문장을 쓰거나, 목록이나 서식을 쓰면 아무것도 시작되지 않고 답도 없습니다.
- 초안이 아닌 작업에 댓글을 달면 문구가 맞아도 아무것도 시작되지 않고 답도 없습니다. Story가 아니거나, Refinement가 아니거나, 지휘자가 담당자인 경우입니다.
  그 작업이 나중에 초안이 되어도 그 댓글로는 시작되지 않습니다. 그때 댓글을 새로 쓰세요.
- 내가 쓴 댓글을 Paca에서 읽지 못하거나, 처리했다는 기록을 남기지 못해도 답이 없습니다. 이유는 `devloop-paca-receiver`의 로그에만 남습니다.
- 문구는 맞는데 그 댓글로 시작하지 못하면, 통과하지 못한 항목의 이름을 적은 댓글이 하나 달립니다. Paca의 응답이 이유라면 그 상태 코드도 적혀 있습니다.
  예를 들어 `assignee`는 담당자가 있다는 뜻, `reporter`는 Analyst의 초안이 아니라는 뜻, `form`은 본문 형식이 맞지 않는다는 뜻, `paca`는 Paca를 읽지 못했거나 Paca가 거절했다는 뜻입니다.
- Paca가 변경을 확인해 주지 않으면, 시작되었는지 알 수 없다는 댓글이 달립니다. 이때는 Story를 직접 확인하세요.
- 이런 댓글마저 쓰지 못하면 `owner_login`에 적힌 사람이 알림을 한 번 받습니다. 무엇이 실패했는지와 Paca의 상태 코드가 적혀 있습니다.
- 댓글 하나로는 한 번만 시작할 수 있습니다. 그 뒤로는 그 댓글로 아무 일도 하지 않습니다.
  프로그램이 꺼져 있을 때 쓴 댓글이나 처리하다가 멈춘 댓글도 나중에 다시 처리하지 않습니다.
  이럴 때나 아무 일도 일어나지 않을 때는 초안을 확인하고 댓글을 새로 쓰세요.

사람이 쓴 초안은 보드에서만 승인할 수 있습니다. 사람이나 지휘자가 쓴 초안에 댓글을 다는 것은 승인이 아닙니다.

**이것은 지휘자가 지키는 규칙이지 잠금장치가 아닙니다.**
지휘자나 Analyst가 쓴 초안이라면, Paca는 지휘자의 계정이 승인 없이 옮기는 것을 막지 않습니다.
누가 언제 옮겼는지는 확인할 수 있습니다. 초안의 **Activity**를 Comments에서 **All activity**로 바꾸면 보입니다.
승인하지 않은 초안이 옮겨졌다면 [paca.md](paca.md#drafts)에 있는 방법으로 되돌립니다.

**Analyst와의 채팅으로 승인할 때, 프로그램이 확인하는 것과 믿고 맡기는 것은 다릅니다. 댓글로 승인할 때는 둘 다 프로그램이 확인합니다.**

- **프로그램이 확인합니다:** Refinement에 있고, 담당자가 없고, 보고자(reporter)가 Analyst이고, 본문 형식이 맞는 Story만 시작됩니다.
  바뀌는 것은 상태(Todo)와 담당자(지휘자)뿐입니다.
- **믿고 맡깁니다:** 사람이 정말 승인했는지는 Analyst만 압니다. Paca에서 그 채팅은 비공개라 프로그램이 읽을 수 없습니다.
  도구의 비밀 값을 가진 사람도 이런 초안을 시작할 수 있습니다. 다른 일은 할 수 없습니다.
- **댓글로 승인하면 사람이 승인했는지도 확인합니다:** 댓글의 작성자는 Paca가 기록하고, 프로그램은 그 댓글을 Paca에서 직접 읽습니다.
  작성자가 프로젝트에 있는 사람이어야 합니다.
- 승인되는 것은 프로그램이 읽는 순간의 초안입니다. 시작하라고 말하기 전에 초안을 읽어 보세요.

## 질문에 답하기

사람의 답이 있어야 일을 이어 갈 수 있을 때, 지휘자는 Story에 댓글로 질문을 남깁니다.
그리고 답할 사람을 담당자로 추가합니다. 그래서 그 Story의 담당자는 지휘자와 사람, 둘이 됩니다.
Story의 상태는 바뀌지 않습니다.

알림은 `owner_login`에 적힌 사람에게만 가고, Story가 다시 진행될 때까지 한 시간마다 다시 갑니다. 다른 사람은 자기가 담당자인 Story가 있는지 보드에서 확인합니다.
이때 쓰기 좋은 보기(view)를 만드는 방법이 [paca.md](paca.md#two-views-worth-saving)에 있습니다.

답하는 방법은 세 가지입니다. 하나만 고르면 됩니다.

1. **Story에 댓글을 답니다.** 하위 작업이 아니라 Story에 답니다. 프로젝트에 있는 사람이면 누구나 답할 수 있습니다.
   할 말은 댓글 하나에 모두 적습니다. 팀은 질문 뒤에 처음 본 댓글을 답으로 받아들이고 일을 이어 갑니다.
2. **담당자에서 자기를 뺍니다.** "내 답을 기다리지 말고 진행하세요"라는 뜻입니다.
3. **채팅으로 지휘자에게 말합니다.**

Story가 다시 진행되면 질문을 받은 사람은 담당자에서 빠집니다.

두 가지 실수를 조심하세요.

- 담당자에서 `devloop-conductor`(지휘자)를 빼지 마세요. 답이 아니라 Story를 넘겨받는 것이 됩니다.
- 자기 작업을 Done으로 바꾸는 것만으로는 답이 되지 않습니다. 질문을 받았다면 댓글도 다세요.

## Story 넘겨받기

팀이 하던 Story를 사람이 직접 하고 싶을 때는 이렇게 합니다.

1. GitHub에 그 Story의 PR이 열려 있는지 봅니다. PR의 브랜치 이름은 `story/<Story의 키>-`로 시작합니다.
   auto-merge가 켜져 있으면 먼저 **Disable auto-merge**로 끕니다. 키트는 다음에 확인할 때에야 끄기 때문에, 그 전에 머지될 수 있습니다.
2. 보드에서 그 Story의 담당자 가운데 `devloop-conductor`(지휘자)를 뺍니다. Story를 지워도 됩니다.

팀은 그 Story에서 완전히 손을 뗍니다. 브랜치와 열려 있는 PR은 그대로 남습니다.
넘겨받은 Story는 팀이 다시 시작하지 않습니다. 팀에게 더 맡길 일이 있으면 새 Story를 만드세요.

## 상태와 담당자 읽기

| 상태 | Story | 팀의 하위 작업 |
|---|---|---|
| Refinement | 초안이거나, 사람이 멈췄거나, 하다가 그만둔 Story | — |
| Backlog, Todo | 시작 전. `devloop-conductor`(지휘자)에게 배정하면 시작합니다 | 시작 전 |
| In Progress | 하위 작업을 구현하고 검토하는 중 | 구현하거나 고치는 중 |
| Review | PR의 빌드와 테스트, 지휘자의 확인, 머지 | 리뷰어나 필터가 보는 중 |
| Done | 머지와 확인이 끝남. 결과가 댓글로 있습니다 | 검토를 통과함 |

- 하위 작업의 담당자는 지금 그 일을 하고 있는 역할입니다.
- Story의 담당자로 `devloop-conductor`(지휘자) 옆에 사람이 있으면, 팀이 그 사람을 기다리는 중입니다.
- 팀이 멈춘 Story는 멈추기 전의 상태로 보입니다. 상태만 보고는 멈췄는지 알 수 없습니다.
  멈춘 이유는 Story의 댓글에 있습니다.

## Story 안에서 내 일 하기

**지휘자가 맡긴 일.** 계정을 만들거나 제품 방향을 정하는 것처럼 사람만 할 수 있는 일이 있습니다.
지휘자는 이런 일을 하위 작업으로 만들어 사람에게 배정합니다. 에이전트는 이 작업을 건드리지 않습니다.
다 하면 Done으로 바꿉니다. 질문을 받았다면 Story에 댓글을 달고, 받지 않았다면 채팅으로 알립니다.

**일을 더할 때.** 진행 중인 Story 아래에 Task나 Bug를 하위 작업으로 만들고 **Todo**에 둡니다.
담당자를 비워 두면 팀이 합니다. 자기를 담당자로 넣으면 자기 일이 되고, Done으로 바꿀 때까지 Story가 기다립니다.

**머지한 뒤에야 할 수 있는 일.** 직접 만들지 말고 지휘자에게 추가해 달라고 말합니다.
머지된 뒤 그 일을 마치면 Done으로 바꿉니다. 채팅으로 따로 말하지 않아도 됩니다.
배포한 뒤에 할 일은 새 Story로 만듭니다.

**일을 뺄 때.** 하위 작업을 Story에서 떼어 내고 지휘자에게 말합니다.

**진행 중인 Story를 멈출 때.** 상태를 **Refinement**로 바꾸고, 담당자인 `devloop-conductor`(지휘자)는 그대로 둡니다.
일하고 있던 에이전트는 하던 일을 마치고, 팀은 새 일을 시작하지 않습니다.
다시 진행시키려면 상태를 원래대로 되돌립니다. 어떤 상태였는지는 지휘자의 채팅과 `devloop-pr-watch`의 알림에 적혀 있습니다.
멈출 때도 다시 진행시킬 때도 채팅으로 따로 말하지 않아도 됩니다. 다만 팀이 질문해 둔 것이 있으면 답은 해야 합니다.
auto-merge가 켜져 있으면 키트가 끕니다. 다만 다음에 확인할 때에야 끄기 때문에, 그 전에 머지될 수 있습니다.
사람이 GitHub에서 직접 끄면, 나중에 팀이 그 커밋을 머지해도 되는지 묻습니다. 이 질문에는 채팅으로 답해야 합니다.

**그 밖에는 상태와 담당자를 그대로 두세요.** 진행 중인 Story와 팀의 하위 작업에서 이 둘을 바꾸면 팀이 멈춥니다.
팀은 사람이 바꾼 내용을 덮어쓰지 않습니다. 어떻게 할지는 [아래](#내가-바꾼-것-때문에-팀이-멈췄을-때)에서 고릅니다.
답 대신 자기를 빼는 것과, 넘겨받으려고 `devloop-conductor`(지휘자)를 빼는 것은 괜찮습니다.

### 내가 바꾼 것 때문에 팀이 멈췄을 때

무엇이 달라졌는지 지휘자가 알려 줍니다. 두 가지 가운데 하나를 고릅니다.

- **원래대로 되돌립니다.** 그리고 지휘자에게 계속하라고 말합니다.
- **바꾼 대로 두겠다고 말합니다.** 무엇을 그대로 둘지 채팅으로 말합니다.
  지휘자가 Story에 댓글로 물었다면 그 뒤에 댓글로 답해도 됩니다. 질문보다 먼저 쓴 댓글은 답이 되지 않습니다.

그대로 둘 수 있는 것은 두 가지입니다.

- **상태.** 일이 다음 단계로 넘어가면 팀이 상태를 다시 바꿉니다.
  머지하기 전에는 Story가 Review에 있어야 합니다. 그때 지휘자가 상태를 바꿔 달라고 부탁합니다.
- **팀이 아직 끝내지 않은 하위 작업의 담당자를 사람 한 명으로 바꾼 것.** 그 작업은 그 사람의 일이 됩니다.
  팀은 더 손대지 않고, 그 사람이 Done으로 바꿀 때까지 머지를 미룹니다.

검토를 통과하지 않은 작업을 Done으로 바꾼 것처럼 그대로 둘 수 없는 것도 있습니다.
그럴 때는 지휘자가 이유와 할 일을 알려 줍니다. 전체 목록은 [paca.md](paca.md#when-your-change-stopped-the-team)에 있습니다.

## 머지와 결과

하위 작업이 모두 끝나면 팀이 PR을 엽니다. `devloop-reviewer-hard`가 빌드하고 테스트합니다.
지휘자는 `Acceptance criteria`를 하나씩 확인합니다.
머지해도 되는지는 에이전트가 아니라 코드(`commands/merge_gate.py`)가 정합니다. 조건이 모두 맞으면 GitHub의 auto-merge가 머지합니다.

보통은 사람이 승인하지 않아도 됩니다. 두 가지 PR만 사람의 승인을 기다립니다.

- 바뀐 줄이 `limits.max_changed_lines`보다 많은 PR. 기본값은 1500줄입니다.
- 승인자가 `human-approval` 라벨을 붙인 PR.

승인자는 `merge_policy.approvers`에 적힌 사람입니다. GitHub에서 PR의 가장 새 커밋에 **Approve**를 남깁니다.
보드나 채팅에서 한 말은 이 승인을 대신하지 못합니다. 미리 준비할 것은 [github-app.md](github-app.md#6-pull-requests-that-need-a-person)에 있습니다.

PR은 Paca에서도 찾을 수 있습니다. Story와 팀이 맡은 하위 작업마다 **Pull requests**(한국어 화면에서는 **풀 리퀘스트**) 칸에 PR이 연결되고, 머지한 뒤에는 머지된 것으로 표시됩니다.
Paca에 레포가 연결되어 있을 때만 그렇습니다. 연결되어 있지 않으면 PR이 열려 있는 동안 Story에 PR 주소가 댓글로 하나 달립니다.
연결하는 방법은 [paca.md](paca.md#connect-the-repository)에 있습니다.
하위 작업을 끝내는 댓글에는 검토를 통과한 커밋의 링크가 있습니다.

머지가 끝나면 지휘자가 Story에 결과를 댓글로 남깁니다. 한 일, PR, 검증한 커밋, 테스트 결과, 남은 확인이 적혀 있습니다.
같은 글이 PR에도 올라갑니다. 그다음 Story가 Done이 됩니다.
하위 작업마다 무엇이 바뀌었고 어떤 검토를 받았는지는 레포의 `doc-tasks/`에 남습니다([doc-tasks.md](doc-tasks.md)).

### Story에 걸린 시간과 숫자

머지된 Story를 닫을 때 표가 Story에 댓글로 한 번 달립니다. 보드에만 올라갑니다.
Paca가 댓글을 확인해 주지 않으면 명령이 `NOT_SHOWN`을 출력하고 그대로 넘어갑니다. 다시 시도하는 명령은 없습니다.
`bin/devloop story stats --story KEY`는 Story 하나의 표를 보여 줍니다. `--all`은 머지되어 닫힌 Story를 한 줄씩 보여 주고, 걸린 시간의 중앙값과 범위도 알려 줍니다.
"not measured"는 0이 아니라 재지 못했다는 뜻입니다. 이 표가 생기기 전의 기록에는 크기, 설정, 팀 준비 시간이 없습니다.
`--json`을 붙이면 표 대신 프로그램이 읽을 값을 출력합니다. 그 안의 `version`은 DEV-451부터 6입니다.

| 숫자 | 무엇인가 | 무엇을 증명하지 않는가 |
|---|---|---|
| 전체 시간과 부분(total, parts) | Story 기록의 항목 사이에 흐른 시계 시간. 세션을 비우기 시작한 때부터, 비우지 않았으면 `open`부터 셉니다. 모든 순간은 한 부분에만 들어갑니다 | 에이전트가 실제로 일한 시간. 기다린 시간과 지휘자가 다음 단계를 기록하기까지의 시간도 들어 있습니다 |
| 멈춤(stopped) | 멈춰 있던 시간을 이유별로 모은 것. 어떤 단계를 끊었든 멈춤으로 셉니다 | 끊긴 단계가 느렸다는 것 |
| 팀 준비(team preparation) | 세션을 비우기 시작한 때부터 `open`까지 | 비우지 않았거나 건너뛰었을 때는 재지 않으므로 아무것도 알 수 없습니다 |
| 나머지(the rest) | 지휘자가 단계 사이에 하는 일. 작업 나누기, 접근 방법 쓰기, 머지 게이트 | 낭비한 시간이라는 것 |
| 횟수(counts) | 일이 되돌아온 횟수 | 지적이 옳았다는 것. 필터가 실패한 검토를 통과로 바꿨어도 검토자가 틀렸다는 증거는 아닙니다 |
| 크기(size) | 머지된 PR의 크기. 테스트와 작업 기록도 들어갑니다 | Story에 코드가 얼마나 필요했는지 |
| 역할별 모델 토큰(model tokens) | 그 역할의 세션에서 모델이 읽고 쓴 양. Claude Code는 서브에이전트의 것도 들어갑니다. 캐시를 뺀 입력(input), 5분짜리와 1시간짜리 캐시 쓰기(cache writes), 캐시 읽기(cache reads), 출력(output)으로 나눕니다. Codex의 캐시 쓰기는 모두 5분짜리로 셉니다 | 일을 얼마나 많이 했는지, 얼마나 잘했는지. 긴 세션은 단계마다 같은 글을 캐시에서 다시 읽습니다 |
| 추정 비용(estimated cost) | 그 역할의 모델 토큰에 `model_prices` 설정에 적은 가격을 곱한 추정값 | 실제로 내는 돈. 청구서가 아니고, 적어 둔 가격이 맞는 만큼만 맞습니다. 구독 요금은 모델 토큰으로 계산하지 않습니다 |
| 역할별 도구 호출(tool calls) | 그 역할이 세션에서 도구를 호출한 횟수. Claude Code는 서브에이전트의 것도 들어가고, Codex는 끝난 호출만 셉니다 | 일을 얼마나 많이 했는지. 호출 한 번으로 많은 일을 할 수도, 아무 일도 안 할 수도 있습니다 |
| 실패한 호출(failed calls) | Claude Code가 오류로 표시한 호출. Codex는 실패한 호출을 빠짐없이 표시하지 않으므로 "not measured"입니다 | 에이전트가 실수했다는 것. 처음에 실패해야 하는 테스트도 들어갑니다 |
| 반복한 호출(repeated calls) | 같은 도구를 똑같은 입력으로 다시 호출했고, 두 호출 사이에 무언가를 바꿨을 수 있는 호출이 없는 횟수 | 필요 없는 호출이었다는 것. 프로그램이 대화를 줄인 뒤처럼 다시 호출하는 것이 맞을 때도 있습니다. Codex는 끝나지 않은 명령을 기록하지 않아 그 사이에 바뀐 것이 없는지 알 수 없으므로, 호출이 하나라도 있는 Codex 세션은 "not measured"입니다 |
| 전체 테스트 실행(full test runs) | `full_test_commands`에 적은 명령을 단어까지 똑같이 실행한 셸 명령줄의 수. 한 줄은 한 번만 셉니다. 적어 둔 명령, 읽기만 하는 명령, `cd` 말고 다른 명령이 함께 있는 줄은 세지 않습니다 | 테스트가 끝까지 돌았거나 통과했다는 것. `npm test \| tail -5`처럼 같은 줄의 다른 명령이 종료 코드를 가려도 셉니다. 셸이 그 명령을 시작하지 못했을 때, `npm test; ls`처럼 파이프가 없어도 줄의 결과에 `npm: command not found` 같은 bash나 zsh의 메시지가 있으면 세지 않습니다. `2>/dev/null`처럼 줄이 그 메시지를 숨기면 그래도 셉니다 |
| 변경 없는 전체 테스트 실행(full test runs without change) | 그 가운데 같은 세션에서 앞선 전체 테스트 실행 뒤에 나왔고, 둘 사이에 무언가를 바꿨을 수 있는 호출이 없는 것. Codex는 한 세션에 전체 테스트 실행이 두 번 이상이면 반복한 호출과 같은 이유로 "not measured"입니다 | 필요 없는 실행이었다는 것. 결과가 늘 같지는 않은 테스트라면 다시 돌릴 이유가 됩니다 |
| semble, chunkhound, agentsview 실행(executions) | 그 역할의 셸 명령이 프로그램을 실행한 횟수. 명령에 적힌 글을 읽어서 셉니다. `devloop agentsview`는 agentsview로 셉니다 | 답이 도움이 되었다는 것, 정확한 횟수. 다른 프로그램이 대신 실행한 것과 반복문의 두 번째부터는 빠지고, `\|\|` 뒤처럼 적혀 있지만 실행되지 않은 것은 들어갑니다 |
| 설정(settings) | Story를 열 때의 키트 커밋, 모델, effort, 에이전트 도구. Story 도중에 `devloop team up`이 에이전트를 이전과 다른 provider, 모델, effort로 시작하면 그 뒤에 `Settings of <역할> from <시각> on` 줄로 새 값을 보여 줍니다 | 키트 커밋과 에이전트 도구가 끝까지 그대로였다는 것, 에이전트가 그 줄의 값으로 실제로 실행되었다는 것. 그 줄은 시작할 때 `workplace.toml`에 있던 값이고, 프로필을 다시 설치하지 않았으면 에이전트는 이전 값으로 실행됩니다. 이전 버전의 키트가 기록한 시작에는 이 줄이 없습니다 |

모델 토큰과 도구 호출은 키트가 이 Story를 위해 비우거나 시작한 세션에서, 세션마다 시작부터 끝까지만 셉니다.
세션을 비우지 않았으면 Story를 열기 전에 에이전트가 마지막으로 쓴 세션을 셉니다. 사람이 직접 세션을 시작해도 Story 기록에 새 항목이 생기지 않습니다.
기록이 이 값이 생기기 전의 것이면 그 역할은 이유와 함께 "not measured"로 나옵니다.
역할의 세션 가운데 하나라도 대화 파일을 찾지 못했거나, 맞는 파일이 둘 이상이거나, 파일이나 그 폴더를 읽을 수 없을 때도 그렇습니다.
다만 Story가 닫힌 뒤, 맞는 대화 파일이 없는 세션 동안 그 역할이 한 일이 없다는 것을 키트가 기록으로 알 수 있으면 그 세션은 0으로 셉니다.
0이 틀린 경우가 하나 있습니다. 세션을 비우지 않고 Story를 열었는데 에이전트가 아직 아무것도 쓰지 않았을 때입니다.
이때는 그 폴더의 더 오래된 세션이 기록될 수 있고, 그 세션에는 Story 동안 쓴 것이 없습니다.

반복한 호출과 테스트 실행 숫자 두 가지는 "적어도 이만큼"이라는 뜻입니다. 확실히 아는 것만 셉니다.
스크립트가 스스로 실행한 것은 빠집니다. `cd app && npm test`가 실패했을 때처럼 테스트까지 갔는지 알 수 없는 실행도 빠집니다.
읽기만 한다고 알려지지 않은 호출은 무언가를 바꿨을 수 있다고 봅니다. 백그라운드 명령, 에이전트, MCP 서버 호출은 세션이 끝날 때까지 그렇다고 봅니다.
그래서 그중 하나가 처음 나온 뒤로는 반복한 호출도, 변경 없는 전체 테스트 실행도 더 세지 않습니다. 다만 변경 없는 전체 테스트 실행을 셀 때만은, 적어 둔 명령이 하나 이상 있고 나머지는 모두 적어 둔 명령이거나 읽기만 하는 명령인 줄을, 백그라운드로 돌렸더라도 변경으로 보지 않습니다.
`cd`가 있는 줄처럼 그 밖의 줄에서 돌린 테스트는 변경 없는 전체 테스트 실행으로 세지 않습니다.
명령의 출력 파일을 읽는 것처럼 명령이 어떻게 되어 가는지 묻는 것일 수 있는 호출은 반복한 호출로 세지 않습니다.

표와 관련된 설정은 세 가지입니다. `conversation_folders`는 Claude Code와 Codex가 대화를 저장하는 폴더입니다.
에이전트를 `CLAUDE_CONFIG_DIR`나 `CODEX_HOME`으로 실행할 때만 바꿉니다.
`model_prices`는 빈 채로 제공됩니다. 팀이 쓰는 모델마다 id와 모델 토큰 100만 개당 가격 다섯 가지를 적습니다. 쓰는 법은 `workplace.toml`의 주석에 있습니다.
역할이 쓴 모델의 가격이 하나라도 없으면 그 역할의 비용은 "not measured"입니다.
`full_test_commands`도 빈 채로 제공됩니다. 팀 저장소의 `AGENTS.md`에 적힌 전체 테스트 명령을 `["npm test"]`처럼 적습니다. 하나마다 명령 하나를 모든 단어까지 적습니다.
`cd app && npm test`처럼 `cd`와 테스트를 이어 붙인 글이나, 파이프, 변수, 명령 앞의 변수 지정, 따옴표 없는 파일 이름 패턴이 든 글은 어떤 명령과도 맞지 않습니다. `workplace check`가 그런 글이 목록의 몇 번째인지 경고로 알려 줍니다.
이 설정이 비어 있거나 잘못되어 있을 때, 또는 명령과 맞을 수 있는 글이 하나도 없을 때 테스트 실행 숫자 두 가지는 "not measured"입니다.

머지된 Story를 닫을 때 표의 숫자 여섯 가지를 Paca에 있는 그 Story의 사용자 정의 필드(custom fields)에도 씁니다. 설정에 필드를 적어 둔 숫자만 씁니다.
필드에 있다고 해서 표에 있을 때보다 더 많은 것을 증명하지는 않습니다.

| `[paca.custom_fields]`의 설정 | 표의 어떤 숫자인가 |
|---|---|
| `total_minutes` | 전체 시간(분) |
| `estimated_cost` | 모든 역할의 추정 비용을 더한 값. 사람이 `model_prices`에 사용한 모델의 가격을 모두 적기 전에는 비어 있습니다. 재지 못한 역할이 하나라도 있을 때도 비어 있습니다 |
| `fix_rounds` | 수정한 횟수(fix rounds) |
| `failed_final_reviews` | 최종 검토에서 수정을 요청한 횟수 |
| `failed_verifies` | PR의 빌드와 테스트가 실패한 횟수 |
| `developer_tool_calls` | 두 개발자의 도구 호출을 더한 값. 둘 중 하나라도 재지 못했으면 쓰지 않습니다 |

- **한 번만 씁니다.** 다시 시도하는 명령은 없습니다. 가격을 나중에 적으면 `stats`의 표는 달라지지만, 이미 닫힌 Story의 필드는 그대로입니다.
- **쓰지 않는 경우가 있습니다.** 재지 못한 숫자는 쓰지 않으며, 0으로 쓰는 일도 없습니다. 두 설정이 같은 필드를 가리키거나, 프로젝트에 그 필드가 없거나, 숫자 필드가 아니면 건너뜁니다.
  명령은 `NOT_SHOWN paca.custom_fields`로 시작하는 줄에 이유를 알려 줍니다. Paca가 쓰기를 거절하거나 확인해 주지 않을 때도 같습니다. 그래도 멈추는 것은 없습니다.
- **설정:** 값에는 Paca의 프로젝트 설정에 보이는 필드의 키를 적습니다. 비워 두면 그 숫자는 쓰지 않습니다. 키에는 영어 소문자, 숫자, `_`만 쓸 수 있습니다.
  Paca의 API로 만들어서 키에 다른 문자가 들어간 필드는 적을 수 없습니다. `bin/devloop check`가 키를 프로젝트와 비교하고, 맞지 않으면 `CUSTOM_FIELDS` 줄로 알려 줍니다.
- **권한:** 키트는 지휘자의 키로 값만 씁니다. 필드를 읽으려면 `tasks:read`가, 값을 쓰려면 그 Story에 대한 `tasks:write`가 필요합니다. `Board Write Permission` 역할에는 둘 다 있습니다.
  키트는 필드도 패널도 만들지 않습니다. 숫자 필드와, 그 숫자를 보여 줄 Paca Dashboard의 패널은 관리자 권한이 있는 사람이 만듭니다.
- **실제 Paca에서는 아직 시험하지 않았습니다.** v0.24.0의 소스를 읽고 확인한 내용입니다([시험한 것과 하지 않은 것](paca.md#what-was-tried-on-a-real-paca-and-what-was-not)).

`paca.time_logging`을 켜 두면, 머지된 Story를 닫을 때 어느 역할이 어느 단계에 얼마나 걸렸는지도 Paca의 Time Logging 플러그인으로 그 Story에 기록합니다.
단계는 코드 작성, 검토, 필터, 수정, PR의 빌드와 테스트, 최종 검토입니다. 단계와 역할마다 시간 기록이 하나씩 생기고, 메모는 `<역할>: <단계>`(영어), 날짜는 Story를 닫은 날(UTC)입니다.

- **분 단위로 적습니다.** 같은 단계와 역할의 초를 Story 전체에서 모두 더한 다음, 1분이 안 되는 나머지는 버립니다.
- **기록하지 않는 시간이 있습니다.** 더해도 1분이 안 되는 것, 멈춘 시간, 머지를 기다린 시간, 팀 준비, 나머지, 그리고 오래된 기록이라 역할을 알 수 없는 시간입니다.
- **에이전트가 실제로 일한 시간을 증명하지 않습니다.** 표와 같은 시계 시간이라 기다린 시간도 들어 있습니다.
  모두 지휘자의 계정으로 기록되므로, Paca가 사람별로 더한 값으로는 역할에 대해 아무것도 알 수 없습니다.
- **한 번만 보냅니다.** 다시 시도하는 명령은 없고, 한 번 실패하면 나머지는 보내지 않습니다.
  플러그인이 없거나, Paca가 거절하거나 확인해 주지 않으면 `close`가 `NOT_SHOWN time logs of <KEY> on the board`로 시작하는 줄에 이유와 빠진 기록을 알려 주고 그대로 넘어갑니다.
  역할을 알 수 없는 시간이 있을 때도 그런 줄에 단계를 알려 주고, 나머지 시간은 기록합니다.
- **설정:** `paca.time_logging`은 꺼진 채(`false`)로 제공됩니다. 키트는 플러그인을 설치하지 않고, 사람의 계정으로는 기록하지 않습니다. Paca Dashboard는 시간 기록이 아니라 사용자 정의 필드를 읽습니다.
- **권한:** 키에는 `projects:read`와, 그 Story에 대한 `tasks:read`, `tasks:write`가 필요합니다. `Board Write Permission` 역할에는 모두 있지만, 그 역할로 시험해 보지는 않았습니다.
  시간을 기록하는 요청만 시험용 Paca에서 해 봤습니다([시험한 것과 하지 않은 것](paca.md#what-was-tried-on-a-real-paca-and-what-was-not)).

두 팀은 같은 종류의 Story로만 비교할 수 있습니다.
어떤 숫자도 에이전트의 목표가 아니며, 에이전트에게 보내는 메시지에 넣지 않습니다.

## 팀이 멈췄을 때

팀이 멈추면 지휘자가 채팅으로 이유를 말합니다. `devloop-pr-watch`는 `owner_login`에 적힌 사람에게 알림을 보내고, 풀릴 때까지 `watch.remind_seconds`(기본 한 시간)마다 다시 보냅니다.
알림은 그 사람을 언급한 GitHub 이슈이고, [Slack을 추가했다면](#누가-무엇을-하나) Slack에도 옵니다. 멈춘 이유와 필요한 일이 적혀 있습니다.
같은 내용이 Story에 댓글로도 남습니다. 이 댓글은 질문이 아니므로, 여기에 댓글로 답해도 팀이 다시 시작하지 않습니다.
팀이 사람에게 질문할 때는 질문 댓글이 그 자리를 대신하고, 사람이 Refinement로 바꿔서 멈췄을 때는 댓글이 없습니다.

| 이유 | 팀이 기다리는 것 |
|---|---|
| `HUMAN_DECISION` | 사람의 답. 사람의 작업을 기다리는 중이면 그 작업을 Done으로 바꾸고 답도 합니다 |
| `HUMAN_APPROVAL` | 승인자가 GitHub에서 가장 새 커밋을 승인하는 것 |
| `DEPENDENCY` | 다른 프로젝트의 일이 끝나는 것 |
| `INFRASTRUCTURE` | 빌드하는 컴퓨터, 네트워크, 권한, 설정을 고치는 것 |
| `AGENT_FAILURE` | 사라졌거나 대답하지 않는 에이전트를 사람이 되살리는 것 |
| `RETRY_LIMIT` | 여러 번 고쳐도 통과하지 못한 일을 어떻게 할지에 대한 결정. 지휘자가 의견을 함께 적습니다 |
| `AFTER_MERGE` | 머지한 뒤에 사람이 하는 확인. 끝나면 그 작업을 Done으로 바꿉니다 |
| `REFINEMENT` | 사람이 Refinement로 바꾼 Story의 상태를 원래대로 되돌리는 것 |

이 가운데 네 가지는 지휘자에게 저절로 전해집니다.
Story에 단 답, GitHub의 승인, 머지한 뒤에 할 일을 Done으로 바꾼 것, Refinement에서 상태를 되돌린 것입니다.
나머지는 해결한 뒤에 채팅으로 지휘자에게 말해야 다시 시작합니다.

- `BOARD_REFUSED`라는 말이 나오면 보드에서 고칠 것이 있습니다.
  사람이 바꾼 것 때문이면 [위의 방법](#내가-바꾼-것-때문에-팀이-멈췄을-때) 가운데 하나를 고릅니다.
  Paca가 하위 작업을 바꾸지 못하게 막은 것이면, 팀의 계정이 아닌 담당자를 빼거나 Refinement에 있는 작업을 Todo로 옮깁니다.
  두 가지에 모두 해당하면 둘 다 해 주세요.
  다른 것은 바꾸지 말고 지휘자에게 말합니다. 자세한 방법은 [paca.md](paca.md#it-stopped-and-says-why)에 있습니다.
- 지휘자가 아예 대답하지 않으면 `bin/devloop team status`로 에이전트의 상태를 봅니다.
  키트는 에이전트를 다시 띄우지 않습니다. 사람이 할 일은 [paca.md](paca.md#it-does-not-answer-at-all)에 순서대로 있습니다.

### 아무 말 없이 멈춰 있을 때

할 Story가 있는데 팀이 움직이지 않으면 `devloop-pr-watch`가 같은 사람에게 알리고, 한 시간마다 다시 알립니다.

- 시작할 수 있는 Story가 10분 넘게 시작되지 않을 때. 알고 있는 이유도 적혀 있습니다.
- 열린 Story가 있는데 10분 넘게 아무도 일하지 않고 기록도 늘지 않을 때. GitHub의 검사나 자동 머지를 기다리는 동안은 빼고 셉니다.
- 에이전트가 일하는 것처럼 보여도 열린 Story의 기록이 2시간 넘게 늘지 않을 때.

`paused`일 때와, `start.sh stop`으로 `devloop-paca-receiver`를 멈춰 시작을 기다리는 Story가 있을 때는 알리지 않습니다. `systemctl stop`으로 멈추면 알림이 옵니다.

**알림으로 알 수 없는 것도 있습니다.** `devloop-pr-watch`가 죽었거나(두 프로그램이 함께 죽었을 때도), 컴퓨터가 꺼졌거나, 알림을 받을 곳이 모두 고장 났을 때입니다.
아무 일도 없고 알림도 없으면 `services/pr_watch/start.sh status`와 `bin/devloop pr_watch test-notify`로 확인합니다.

### 세션을 비우지 못해 Story가 기다릴 때

일곱 세션을 모두 비워야 다음 Story가 시작됩니다. 그러지 못하면 `owner_login`에 적힌 사람이 알림을 받습니다.
기다리는 동안 알림은 `watch.remind_seconds`(기본 한 시간)마다 그때의 원인을 담아 다시 옵니다. 실패 알림은 따로 옵니다.
원인이 바뀌어도 그 사이에는 새 알림이 오지 않으므로, 최신 원인은 `state/devloop-paca-receiver/log.md`에서 확인합니다.

| 알림 제목 | 뜻과 할 일 |
|---|---|
| `... was not started: the sessions were not all cleared` | 비우다가 실패했습니다. 어느 에이전트에서 왜 멈췄는지 적혀 있습니다. 그 창을 확인한 뒤 아래 명령을 실행합니다 |
| `... still waits for the clearing of the sessions` | 비울 수 있을 때를 오래 기다리고 있습니다. 적혀 있는 원인을 해결하면 저절로 이어집니다. 기다리지 않으려면 아래 명령을 실행합니다 |

`bin/devloop clearing skip --by <이름>`을 실행하면 세션을 더 비우지 않고 다음 Story를 시작합니다.

## 지휘자가 스스로 알지 못하는 것

다음은 아무도 지휘자에게 알려 주지 않습니다. 채팅으로 말해 주세요.

- 팀이 묻지 않았는데, 머지하기 전에 할 자기 작업을 Done으로 바꿨을 때.
  사람이 PR을 직접 머지해서 그때까지 남아 있던 작업도 마찬가지입니다.
- 팀이 묻지 않았는데 Story에 댓글을 달았을 때. [초안을 시작한 댓글](#초안-승인하기)은 말하지 않아도 됩니다.

Story를 그만두고 싶을 때도 지휘자에게 말합니다.
지휘자는 이유를 Story에 적고, 자기만 담당자로 남긴 채 Refinement로 옮깁니다.
이 Story는 초안이 아니며, 다시 시작되지 않습니다.

## 키트를 업데이트할 때

명령 파일이 `bin/`에서 `commands/`로, `devloop-pr-watch`와 `devloop-paca-receiver`가 `services/`로 옮겨졌습니다.
프로필의 틀, 에이전트의 지침서(playbook), Analyst는 `agents/` 아래 폴더로, `clones.sh`와 권한 정책은 `setup/`으로 옮겨졌습니다. 예전 경로는 없어졌습니다.
그런데 옮겨지기 전에 시작하거나 설치한 것은 예전 경로를 계속 씁니다.
설치된 프로필은 저마다 자기 지침서를, 지휘자의 프로필은 보드 도구까지 예전 경로로 부릅니다. 돌고 있는 `devloop-pr-watch`는 머지 게이트와 `gh_app`을, 설치된 유닛은 자기 프로그램을 예전 경로로 부릅니다.
에이전트 일곱의 역할 이름에서는 `developer-hard`처럼 팀 이름이 빠졌고, CAO에 있는 프로필과 창의 이름에는 그대로 있습니다. 그 이름은 이제 `team.name`과 역할로 만들고, 설정 `profile`은 없어졌습니다. 설정에 예전 역할 이름이나 `profile`이 있으면 2번을 마칠 때까지 설정을 읽는 명령은 모두 멈추고, 두 프로그램은 시작되지 않습니다.
이미 돌고 있는 프로그램은 [마지막으로 올바르게 읽은 설정](paca.md#when-a-file-is-wrong)으로 계속 돌고, 이 사실을 한 번 알립니다.

**이번 업데이트에서는 `bin/devloop workplace convert`와 `bin/devloop team install`을 실행하고 팀을 새로 시작해야 합니다.** 설정과 프로필이 이미 새 이름이어도 그렇습니다.
팀을 새로 시작할 때까지는 돌고 있는 에이전트를 예전 것으로 보고, Story를 시작하지 않습니다.

그래서 Story와 Story 사이에 업데이트합니다. 앞 Story가 완전히 끝났고, 머지를 기다리는 PR이 없고, 곧 시작될 Story도 없을 때입니다.
`state/clearing.json` 파일이 있고 그 안의 `state`가 `asked`, `saved`, `clearing` 가운데 하나이면 곧 Story가 시작됩니다. 이때는 그 Story가 끝난 뒤에 업데이트합니다.
차례를 기다리는 Story가 있으면, 앞 Story가 아직 진행 중일 때 `devloop-paca-receiver`를 멈춥니다. 그러면 다음 Story가 이어서 시작되지 않습니다. 그동안 보드에서 답하거나 멈춘 것은 지휘자에게 직접 말합니다.
키트 폴더에서 아래 순서대로 합니다. 파일은 2번에서 고치라고 할 때만 손으로 고칩니다.

1. 업데이트하기 전에 두 프로그램을 멈춥니다: `pr-watch/start.sh stop`, `paca-receiver/start.sh stop`.
   유닛으로 돌린다면 `systemctl --user stop devloop-watch devloop-paca-receiver`입니다.
   `services/`가 이미 있는 키트라면 그 대신 `services/pr_watch/start.sh stop`과 `services/paca_receiver/start.sh stop`으로 멈춥니다.
   세션과 유닛 `devloop-watch`의 이름은 이제 `devloop-pr-watch`입니다. 이미 새 이름을 쓰는 키트라면 그 이름으로 멈춥니다. 새 `start.sh stop`은 예전 이름의 프로그램을 찾지 못합니다.
   `team.name`이 다른 팀에서는 유닛의 이름이 이와 다를 수 있고, 이 이름의 유닛이 다른 키트의 것일 수도 있습니다.
   `grep -lxF "WorkingDirectory=$PWD" ~/.config/systemd/user/*.service`가 보여 주는 것이 이 키트의 유닛입니다. 그 유닛을 멈추고, 4번에서 쓸 수 있게 이름을 적어 둡니다.
   예전 것이 아직 돌고 있으면 2번에서 `OLD_PROGRAM devloop-watch`로 시작하는 줄이 멈추는 방법을 알려 주고, 새 프로그램은 시작되지 않습니다.
2. 키트 폴더를 업데이트하고, 설정을 새 키트에 맞게 바꿉니다: `bin/devloop workplace convert`.
   설정이 JSON이든 TOML이든 명령은 같습니다. 모두 이미 맞으면 `ALREADY`라고 하고 아무것도 바꾸지 않습니다.
   이 명령은 `workplace.local.toml`을 새 이름으로 쓰고(`RENAMED`, JSON에서 바꿀 때는 `CONVERTED`) `profile`을 뺍니다(`REMOVED`). CAO에서 에이전트의 이름이 달라지면 새 이름도 알려 줍니다.
   `state/team.json`과 `state/clearing.json`의 이름도 바꿉니다. 화면에는 이름만 보여 줍니다.
   설정 파일을 새로 쓸 때는 예전 파일을 `workplace.local.json.old`나 `workplace.local.toml.old`로 남깁니다.
   `state/clearing.json`에만 예전 이름이 있으면 `RENAMED the roles in state/clearing.json`이라고 하고 다른 것은 바꾸지 않습니다.
   `REFUSED`라고 하면서 손으로 고칠 것을 알려 주면, 고칠 파일을 먼저 복사해 두고, 고친 다음 다시 실행합니다.
   업데이트 전에는 문제없던 설정도 이제 거부될 수 있으니, 이어서 바로 `bin/devloop workplace check`로 확인합니다.
   그다음 프로필을 다시 설치합니다: `bin/devloop team install`.
   이 키트가 이제 쓰지 않는 프로필이 설치되어 있으면 하나마다 `NOT_USED <name>`을 보여 줍니다. 예전 `team.name`의 프로필도 나옵니다. 지우지는 않습니다.
   `REFUSED team.name was changed`라고 하면, 돌고 있는 에이전트의 이름이 이제 설정에서 나오는 이름과 다르거나(`profile`에 직접 정한 이름을 썼을 때), `state/team.json`에 예전 역할 이름이 남아 있는 것입니다. `convert`는 설정 파일을 새로 쓰지 않을 때 그 이름을 그대로 둡니다. 어느 쪽이든 3번처럼 팀의 세션을 먼저 닫고 설치합니다. 아직 돌고 있는 프로그램의 이름이 나오면 그 줄이 알려 주는 대로 멈춥니다.
   `REFUSED the settings name the session`은 `team.name`이 `devloop`이 아니고 `cao.session`이 비어 있을 때 나옵니다. 이제 세션 이름이 팀 이름에서 나오기 때문입니다. 그 줄에 나온 세션을 닫거나, 그 줄이 알려 주는 대로 그대로 씁니다. 두 프로그램의 이름도 같은 방식으로 `team.name`에서 나옵니다.
   [검색 도구](agent-tools.md)를 쓴다면 그 안내문도 예전 것이 됩니다. `bin/devloop agent_tools setup`을 실행합니다.
   기본 설정에서 semble은 지휘자를 포함한 일곱 에이전트 모두, AgentsView는 지휘자만 씁니다. ChunkHound도 일곱 에이전트 모두의 것이지만 꺼져 있어서 따로 켜야 합니다.
   ChunkHound의 인덱스는 키트가 만듭니다: `bin/devloop agent_tools index`. 자세한 내용은 [agent-tools.md](agent-tools.md#chunkhounds-index)에 있습니다.
   이번 업데이트에서는 `setup`을 꼭 한 번 실행해야 합니다. 지휘자는 이제 `bin/devloop agentsview`로만 다른 에이전트의 세션을 찾아보는데, 예전 안내문에는 `agentsview`를 직접 부르라고 적혀 있습니다.
   이 명령은 AgentsView 0.53.0에 맞춰 만들었습니다. 찾아보기 전에 매번 세션을 새로 읽어 들이고, 이 컴퓨터 안에서만 접속되는 서버를 씁니다. 명령이 시작한 서버는 한동안 쓰지 않으면 AgentsView의 설정에 따라 저절로 끝납니다.
   컨테이너에서 0.53.0으로 `agentsview source sync`와 127.0.0.1 서버를 통한 검색이 되는 것까지는 보았습니다. 명령 자체는 0.53.0의 문서와 소스를 보고 만들었고, 진짜 AgentsView가 아니라 대역 프로그램으로 테스트합니다.
   어떤 폴더를 읽는지, 무엇이 컴퓨터 밖으로 나가는지, 무엇을 거절하는지는 [agent-tools.md](agent-tools.md#a-look-into-agentsview)에 있습니다.
   레포의 `AGENTS.md`에 있는 부분은 평소처럼 `bin/devloop agent_tools write --into <clone>`으로 새로 씁니다.
3. CAO에서 팀의 세션을 닫습니다. 키트는 세션을 끝내지 않고, `bin/devloop team up`은 돌고 있는 에이전트를 그대로 둡니다.
   지휘자의 세션에만 있던 내용은 이때 사라집니다. 그다음 팀을 다시 시작합니다: `bin/devloop team up`.
   돌고 있는 에이전트는 그때까지 예전 프로필의 내용을 그대로 씁니다.
   이제 2번에서 `NOT_USED`로 나온 프로필은 다른 키트가 쓰지 않으면 지워도 됩니다: `cao profile remove <name>`.
4. 두 프로그램을 다시 시작합니다: `services/pr_watch/start.sh`, `services/paca_receiver/start.sh`.
   유닛으로 돌린다면 맞는 이름부터 봅니다. `bin/devloop workplace names`가 `unit`으로 보여 줍니다. `devloop` 팀은 `devloop-pr-watch.service`와 `devloop-paca-receiver.service`입니다. 다른 팀은 아래에서 이 두 이름 대신 자기 팀의 이름을 씁니다.
   그다음 `grep ExecStart ~/.config/systemd/user/*.service`로 확인합니다. 두 이름의 유닛이 다 있고 이 키트 폴더의 `bin/devloop`을 부르면 시작만 합니다:
   `systemctl --user start devloop-pr-watch devloop-paca-receiver`.
   그렇지 않으면 예전 경로나 예전 이름의 복사본이므로, 다시 설치하고 시작합니다. 이 키트의 예전 이름 유닛은 꺼 두어야 합니다. 그러지 않으면 다음에 로그인할 때 다시 시작됩니다.

   ```sh
   # 다른 팀은 자기 팀의 두 이름을 .service 없이 적습니다.
   watch=devloop-pr-watch receiver=devloop-paca-receiver
   # 다른 팀은 다음 줄에, 1번에서 적어 둔 유닛 가운데 이 두 이름이 아닌 것을 적습니다. 없으면 그 줄은 뺍니다.
   systemctl --user disable --now devloop-watch
   cp services/pr_watch/devloop-pr-watch.service ~/.config/systemd/user/$watch.service
   cp services/paca_receiver/devloop-paca-receiver.service ~/.config/systemd/user/$receiver.service
   sed -i "s#@KIT@#$PWD#" ~/.config/systemd/user/$watch.service ~/.config/systemd/user/$receiver.service
   # devloop-watch.service 같은 예전 유닛에서 EnvironmentFile을 켜 두었을 때만:
   # sed -i 's/^# EnvironmentFile/EnvironmentFile/' ~/.config/systemd/user/$watch.service
   systemctl --user daemon-reload && systemctl --user enable --now $watch $receiver
   ```

이 순서는 지금까지 파일이 옮겨진 모든 변경과 새 이름에 함께 맞습니다. 한 번만 다시 시작하면 됩니다.

**끝나지 않은 Story가 아직 있으면** 키트의 코드를 업데이트하기 전 버전으로 되돌립니다. 설정은 그대로 둡니다. 2번에서 설정이 이미 바뀌었다면 `.old` 파일도 제자리로 되돌립니다. 두 프로그램을 다시 시작하고, 그 Story가 끝나면 1번부터 합니다.
이때 `workplace convert`는 바꿀 설정이 없어도 `REFUSED <KEY> is not closed`라고 합니다. 다음 Story를 위해 세션을 비우는 중이면 `REFUSED the clearing before <KEY> is not over`라고 합니다.
바꿔야 할 설정이 있으면 2번을 마칠 때까지 설정을 읽는 명령도 모두 멈춥니다.
그래서 그 Story의 PR에 auto-merge가 켜져 있으면 곧바로 되돌리거나 GitHub에서 auto-merge를 끕니다. 그때까지는 `devloop-pr-watch`도 `bin/devloop merge_gate --story <KEY> --disarm`도 끄지 못해서, GitHub가 머지할 수 있습니다.

**명령이 도중에 끊겼다면** 다시 실행합니다. `REFUSED workplace.local.toml.old is there already`라고 나오면 설정은 예전 그대로이고 온전합니다. 그 파일을 다른 곳으로 옮기고 한 번 더 실행합니다.
JSON 파일이 `workplace.local.toml` 옆에 아직 있으면 다 끝난 것입니다. TOML 파일을 읽고, `bin/devloop workplace check`가 남은 JSON 파일을 알려 줍니다. 그 파일은 백업으로 두어도 됩니다.

**바꿔야 할 설정을 2번에서 잊고 바꾸지 않았다면** 설정을 읽는 명령은 모두 `configuration_error`를 내고 멈추면서 `bin/devloop workplace convert`를 알려 줍니다.
`devloop-paca-receiver`와 `devloop-pr-watch`도 시작되지 않으며, 알림은 오지 않습니다. 아직 돌고 있던 프로그램만 계속 돌고, [알림을 한 번](paca.md#when-a-file-is-wrong) 보냅니다.
이때는 2번부터 이어서 합니다.

**프로필을 설치하거나 팀을 다시 시작하는 것을 잊었다면** 설치된 프로필이 없어진 파일을 부르거나 역할이 바뀌기 전의 것일 때, 그리고 팀이 설정과 다른 이름의 프로필로 돌고 있을 때 키트가 알아챕니다.
그때 `bin/devloop team up`은 아무것도 시작하지 않고 아래 줄 가운데 하나를 보여 줍니다. 마지막 줄이면 `bin/devloop team status`도 멈춥니다.
예전 팀이 아직 돌고 있으면 Story 전에 세션을 비우는 일도 멈춥니다. `owner_login`에 적힌 사람이 `<KEY> waits, and no session is cleared:` 뒤에 이 줄들 가운데 하나의 내용이 적힌 알림을 받습니다. 팀을 다시 시작하는 것만 잊었을 때도 이 알림이 옵니다. `up`은 이것을 이름으로만 알아챕니다. 에이전트가 설정에서 나오는 이름으로 돌고 있으면 `UP_ALREADY`라고 합니다.
`workplace convert`가 설정 파일을 새로 쓰지 않았다면 `state/team.json`에 에이전트의 예전 이름이 남아 있을 수 있습니다. 그러면 알림에는 `a Story waits, but the conductor is not running`이라고 나옵니다. 이때도 Story는 시작되지 않습니다.

```
OLD_PROFILE the installed profile of <name> names <file>, which is not in the kit: run bin/devloop team install
OLD_PROFILE the team's profiles are from before the roles changed: close its session in CAO, then run bin/devloop team install and bin/devloop team up
OLD_SESSION the team runs with other profiles than the settings name: close its session in CAO, then run bin/devloop team install and bin/devloop team up
```

에이전트의 이름이 예전 키트의 이름도 아니고 설정에서 나오는 이름도 아니거나, `state/team.json`에 그런 예전 역할 이름이 남아 있으면 `install`, `up`, `status`가 그 대신 `REFUSED team.name was changed`라고 할 수 있습니다. `up`은 설치된 프로필을 먼저 보므로 그보다 먼저 `OLD_PROFILE`이라고 할 수 있습니다. [바꾸는 순서](#설정을-바꿀-때)를 보세요.

어느 경우든 팀의 세션을 먼저 닫고 2번과 3번을 합니다. 프로필만 설치해서는 안 됩니다. 돌고 있는 에이전트는 예전 내용을 그대로 씁니다.
예전 세션은 닫았는데 새 이름의 프로필이 없다면 `bin/devloop team up`이 `FAILED launch conductor`라고 합니다. 이때는 2번을 하고 팀을 시작합니다.

**그대로 두는 것**도 있습니다. 복사본이거나 키트의 파일 밖에 있는 것입니다.

- 클론과 `state/paca-policies/`에 채워 둔 권한 정책: `setup/clones.sh`도 `bin/devloop workplace policies`도 다시 실행하지 않습니다.
- 이름이 새 이름이고 이미 `bin/devloop`을 부르는 유닛: 4번처럼 확인합니다.
- `state/watch/`와 `state/paca-receiver/`에 있는 기록: 프로그램은 이제 `state/devloop-pr-watch/`와 `state/devloop-paca-receiver/`에 쓰고, 예전 기록을 이어받지 않습니다. 그래서 아직 해결되지 않은 일의 알림은 한 번 더 옵니다.
- Paca에 있는 Analyst와, CLI가 있는 컴퓨터에 복사해 둔 Analyst의 도구: 그 CLI의 설정이 이 키트 폴더 안을 가리킬 때만 새 경로 `agents/analyst/start_tool.py`로 바꿉니다.

## 설정을 바꿀 때

설정은 키트 폴더의 `workplace.local.toml`에서 바꿉니다. 돌고 있는 두 프로그램은 회차(round)마다 설정 파일을 다시 읽습니다.
쓰다 만 파일도 올바른 TOML이면 바뀐 설정으로 받아들여집니다. 그래서 옆에 새 파일을 다 써 놓고 이름을 바꿔 한 번에 저장합니다.
그다음 `bin/devloop workplace check`로 확인합니다.

| 언제부터 적용되나 | 설정의 예 |
|---|---|
| 각 프로그램의 다음 회차 | `paused`, `merge_policy`, `limits`, `watch.interval_seconds` |
| 다음 Story. 열린 Story가 없으면 다음 회차 | `repo`, `base_branch`, `checks`, `doc_tasks`, 그리고 `paca`의 주소(`url`), 프로젝트, 상태와 유형의 이름, 멤버와 계정, `enabled` |
| 다시 시작한 뒤 | `paca_receiver`의 이름, 주소, 포트, 경로, 인증서, 비밀 값 파일, `watch.name`, `paca.mcp`, `cao.session`, `cao.group`, `team.name`과 거기서 나오는 설정, 에이전트의 `provider`, 모델, effort, 작업 폴더 |

모든 설정이 나뉜 표는 [paca.md](paca.md#when-a-change-takes-effect)에 있습니다.

- `devloop-paca-receiver`의 회차는 길어야 5초 간격이지만, 하던 일이 끝나야 다음 회차가 옵니다. `devloop-pr-watch`는 `watch.interval_seconds`(기본값 300초)마다 봅니다.
- `paused`를 켜도 이미 하고 있던 Story 전달이나 세션 비우기는 끝까지 갑니다.
- 머지 게이트처럼 설정을 쓰는 명령은 실행할 때마다 파일을 읽으므로 다음 Story를 기다리지 않습니다. 다음 Story나 다시 시작하기를 기다리는 설정은 Story와 Story 사이에 바꾸세요.
- Story 도중에 바꾼 `merge_policy`와 `limits`는 진행 중인 Story에도 적용됩니다. 그때까지 센 횟수는 그대로이고, 이미 멈춘 Story는 답할 때까지 멈춰 있습니다.
- 파일을 읽을 수 없거나 이번 회차에 적용될 설정이 잘못되었으면, 프로그램은 마지막으로 올바르던 설정을 통째로 계속 쓰고 알림을 한 번 보냅니다. 고치면 로그에 `the settings are good again`이 남습니다.
  기다리는 설정의 잘못은 그 설정이 적용될 때나 프로그램을 다시 시작할 때에야 드러납니다. `bin/devloop workplace check`는 바로 알려 줍니다.
  `devloop-pr-watch`는 자기 표인 `watch`만 검사합니다.
- 적용되었는지는 `state/devloop-paca-receiver/log.md`와 `state/devloop-pr-watch/log.md`에서 봅니다.
  `settings changed: ...`는 지금 적용되었다는 뜻입니다. `... the change waits until <KEY> is closed`는 그 Story가 끝나기를, `... the change takes effect after a restart of ...`는 다시 시작하기를 기다린다는 뜻입니다.

**`team.name`에서 나오는 설정**은 `cao.session`, `cao.group`, `paca_receiver.name`, `watch.name`과, `clones_folder`에 폴더를 적었을 때의 `clones`입니다. 비어 있을 때만 그렇고, 직접 적은 값은 그대로 씁니다.
직접 적은 값이 다른 팀의 이름에서 나오는 값이면 `bin/devloop workplace check`가 `WARN` 줄로 알려 줍니다.

**`team.name`을 바꾸면** 에이전트의 이름뿐 아니라 세션, 두 프로그램, 클론도 함께 바뀝니다. Story와 Story 사이에 이 순서대로 합니다.

1. CAO에서 팀의 세션을 닫습니다.
2. 아직 예전 이름일 때 두 프로그램을 멈춥니다: `services/paca_receiver/start.sh stop`, `services/pr_watch/start.sh stop`. 유닛으로 돌린다면 유닛마다 `systemctl --user disable --now <name>`을 실행합니다.
3. 설정을 바꾸고 `bin/devloop workplace check`로 확인합니다. 새 이름은 `bin/devloop workplace names`가 보여 줍니다.
4. `setup/clones.sh`를 실행합니다. `clones_folder`에서 경로가 나오는 클론은 경로가 바뀌었으므로 새로 만들어집니다. `[clones]`에 경로를 직접 적은 클론은 그 경로 그대로 계속 씁니다.
   직접 적은 클론도 새 구조로 바꾸려면, 실행하기 전에 그 경로를 비우고 `clones_folder`를 적습니다.
   예전 클론은 저절로 지워지지 않습니다. `bin/devloop workplace names`에 그 폴더가 나오지 않고, 직접 적은 `workdir`도 그 폴더를 가리키지 않고, 필요한 것이 남아 있지 않을 때만 직접 지웁니다.
5. `bin/devloop team install`, 이어서 `bin/devloop team up`을 실행합니다.
6. 두 프로그램을 시작합니다. `start.sh`는 새 이름을 스스로 씁니다. 유닛은 `.service` 파일의 첫 줄들에 적힌 대로 새 이름으로 설치합니다.

열린 Story가 있거나 예전 이름의 에이전트나 프로그램이 아직 돌고 있으면 `install`, `up`, `status`가 `REFUSED team.name was changed`라고 하고 아무것도 바꾸지 않습니다.
그 Story와, 에이전트와 그 세션, 그리고 프로그램마다 예전 이름으로 멈추는 명령을 알려 줍니다. 이름을 직접 적은 프로그램은 그 이름을 그대로 쓰므로 나오지 않습니다.
**열린 Story가 있으면** 예전 설정으로 되돌리고 그 Story를 먼저 끝냅니다. 그다음 1번부터 합니다.

돌고 있는 팀의 이름이 설정과 다른 동안에는 Story도 시작되지 않습니다. `install`은 예전 이름의 프로필마다 `NOT_USED <name>`을 보여 주고 지우지는 않습니다.
Paca에 있는 계정과 프로젝트의 이름은 직접 바꿉니다. 일곱 계정이 어떤 이름이어야 하는지는 `bin/devloop check`가 알려 줍니다. 프로젝트의 이름은 키트가 묻지 않습니다.

무엇을 어떻게 다시 시작하는지, 로그의 나머지 줄은 무슨 뜻인지는 [paca.md](paca.md#when-a-change-takes-effect)에 있습니다.

## 자세한 내용이 있는 곳

아래 문서는 모두 영어입니다.

| 알고 싶은 것 | 문서 |
|---|---|
| 키트 전체, 에이전트의 모델, 설치 순서, 파일 목록 | [README](../README.md) |
| Paca 쪽 [설치](paca.md#set-up), [설정](paca.md#the-settings), [https](paca.md#https-on-a-private-network), [저장해 둘 보기](paca.md#two-views-worth-saving) | [paca.md](paca.md) |
| Paca의 웹훅 플러그인과 `devloop-paca-receiver` | [paca-webhook-plugin.md](paca-webhook-plugin.md) |
| 팀의 계정이 Paca에서 할 수 있는 일, 역할 `Board Write Permission`과 `Board Read Permission`. 예전 이름의 역할을 쓰는 설치도 그대로 돌아갑니다 | [setup/paca_policies/README.md](../setup/paca_policies/README.md) |
| 팀을 하나 더 만드는 순서 | [paca.md](paca.md#a-new-team) |
| Analyst를 두는 방법 | [paca-analyst.md](paca-analyst.md) |
| GitHub App과 브랜치 보호 | [github-app.md](github-app.md) |
| 무엇이 무엇과 어떻게 연결되는지, 얼마나 자주, 시간 제한은 얼마인지 | [connections.md](connections.md) |
| 레포에 남는 작업 기록 | [doc-tasks.md](doc-tasks.md) |
| 원래 키트의 시험에서 알게 된 것 | [test-run.md](test-run.md) |
