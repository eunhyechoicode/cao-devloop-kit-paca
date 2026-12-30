# The Analyst in Paca

The Analyst is an agent that people talk to in Paca's chat. It asks what is meant, looks for similar work, reads the
code and writes drafts in Refinement that the conductor can take unchanged. It runs in Paca and is no role of the kit.

This page is for the person who installs Paca v0.24.0. **All of it is read in Paca's source and not tried.**

The set-up is in `agents/analyst/`. The file for the import is `analyst.json`; `bin/devloop analyst` makes it from
the texts beside it.

## Import it

An administrator of the project does this once.

1. **Choose the provider and the model.** Copy `agents/analyst/analyst.json` into `state/` and replace
   `choose-at-installation` in `llm_provider` and in `llm_model` with names from Paca's own list, which is
   `services/agent-runner/data/llm_models.json` in its source. The kit decides neither. While the placeholder stands,
   Paca refuses the import. Only when it cannot reach its list does it just warn (`could not verify llm_model`): do
   not import with the placeholder then.
2. On the project's Agents page press **Import** and choose the copy.
3. **Choose the role Analyst by hand, and no other.** A bundle carries no role: the agent gets what you choose here.
4. Press **Preview**, read what it says, then **Apply**.
5. Enter the provider's API key on the agent's page. No key is in the file.
6. Put the id from the address of the agent's page into `paca.accounts.analyst` in `workplace.local.toml`, and do what
   [the page on the roles](../setup/paca_policies/README.md#put-them-into-paca) says for an id that changes. Without it the
   conductor may not start the Analyst's drafts.

## Ways to run it

The bundle is for the first way. An agent's type cannot be changed after the import: for another way create a new agent
by hand, also with the role Analyst alone, and do step 6 with its id.

| Type in Paca | It needs | How it gets the kit's rules and Story format | What keeps it from pushing |
|---|---|---|---|
| LLM | a model key; it runs in a container on Paca's server | from the bundle | its role |
| Provider CLI | an environment of the project in Paca, with the CLI signed in there | Claude Code: from its Skills tab, see below. Codex, Cursor and Gemini CLI: no way was found, so they get **neither** | its role, as long as the environment holds no other git login |
| ACP | Paca's bridge on a person's machine, with a CLI signed in there and Paca's MCP server in it, set up with the agent's own key | Paca passes no skill on: install the skill in that CLI | trust: the CLI runs with that person's own logins, git and GitHub included |

`bin/devloop analyst skill` prints the skill:

- **Claude Code in an environment:** add it in the agent's Skills tab under the name `devloop-story`.
- **ACP:** install Paca's own skills in the CLI as the agent's page shows, and put this one beside them, for Claude Code
  as `~/.claude/skills/devloop-story/SKILL.md`.

In every way Paca holds the writes on the board to the role: tasks only in Refinement, unassigned and in no sprint.
Over ACP that is so only for what the CLI does with the agent's key.

## Let it start a draft that you approve

This is optional. Without it everything works as before: the Analyst starts nothing and says how a person approves.
With it you can tell the Analyst in chat to start one of its drafts. It calls the tool `start_draft`, and the kit's
receiver checks the draft and starts it. [What is checked, and what is trust](paca.md#drafts), is on the page for the team.

**A comment starts such a draft without the tool and without its secret.** It needs only `paca.accounts.analyst`, without
which this way does not exist, and [the webhook](paca-webhook-plugin.md). A person of the project comments on the draft,
and the whole comment is `start`, `start it`, `start this`, `start this draft`, `start this story`, `/start`, `시작`,
`시작해`, `시작해줘`, `시작해 주세요`, `진행해`, `진행해줘` or `진행해 주세요`. Here a check holds the approval: Paca writes the
author of a comment, and the receiver reads the comment from Paca. Capitals and spaces do not matter, and one mention
from the editor's menu in front and an end mark such as `.` or `!` may be there. A question mark, a longer sentence, a
list or styled text starts nothing and gets no answer. When the draft fails a check, one comment names the check. Each
comment is good for one start, also when the receiver did not run or stopped in between; to try again, write a new one.
[The page for the team](paca.md#drafts) has the details.

The rest of this section is about the tool.

| Type in Paca | Does it get the tool? |
|---|---|
| ACP | yes, as an MCP server of the CLI on the person's machine. The secret is on that machine too |
| LLM | no: it runs no CLI |
| Provider CLI | not looked at |

1. **The secret.** Make a new one, for example with `openssl rand -hex 32`, in a file with mode 0600. It is not the
   webhook's and not a key of Paca. Put its path on the kit's machine into `paca_receiver.start_secret_file` in
   `workplace.local.toml`, and start the receiver again.
2. **The CLI's machine** needs the Python that the kit's [.tool-versions](../.tool-versions) names, and has to reach the
   receiver. Copy `agents/analyst/start_tool.py` to it, and the secret into a file with mode 0600.
3. **The entry in the CLI.** For a CLI that takes `mcpServers` it looks like this. **It was not tried with a CLI.**

   ```json
   {"mcpServers": {"devloop-start": {
     "command": "python3",
     "args": ["/opt/devloop/start_tool.py"],
     "env": {"DEVLOOP_START_URL": "https://receiver.example.com:9890/paca/start",
             "DEVLOOP_START_SECRET_FILE": "/opt/devloop/start-secret",
             "DEVLOOP_START_CERT_FILE": "/opt/devloop/receiver.pem"}}}}
   ```

   The URL is the receiver's own, with `/start` behind its path. `DEVLOOP_START_CERT_FILE` is the receiver's
   certificate; leave it out when the machine trusts that already. Copy it again after each renewal, or name the
   certificate of the authority that signed it instead.
4. **The clocks** of the two machines have to agree within `paca_receiver.max_age_seconds`.
5. **The rules.** Install the skill `devloop-story` again if the CLI has an older one.

The Analyst tells you what the tool answers:

| The answer | What it means |
|---|---|
| `Started` | the draft is in Todo with the conductor, and waits for its turn. It also says whether the comment that records the approval is there |
| `This did not start`, with a reason | nothing was changed. Put the reason right, then ask again. When the settings do not name the Analyst, do step 6 of the import and start the receiver again |
| the same with `HTTP 401` or `HTTP 404` | 401: the two secrets differ, or the URL lacks `/start`. 404: another path, or the kit's side has no secret |
| the same with `HTTP 400` or `HTTP 503` | 400: most likely the clocks. 503: the receiver cannot read or write `state/devloop-paca-receiver/starts.json`. A broken one stops every start until a person removes it |
| `Nothing was sent`, or `could not be reached` | the key or one of the three settings is wrong, or the receiver does not run or is not trusted |
| `It is not known`, or `already taken` | look at the draft: in Todo with the conductor it is started |

## Check it after the installation

- [ ] The Team page shows the agent with the role Analyst and no other.
- [ ] The skill `devloop-story` is there: in the agent's Skills tab (LLM, and Claude Code in an environment) or among
      the CLI's own skills (ACP). As a Provider CLI, Codex, Cursor and Gemini CLI do not have it.
- [ ] Ask it in chat for something small and vague. It asks back, then writes a draft: type Story, status Refinement,
      assigned to nobody.
- [ ] The draft's description passes: `bin/devloop story_check <file>` prints `FITS`.
- [ ] Ask for something large. It writes several Stories with `blocks` links, and no epic.
- [ ] Report a bug. The draft is a Story too.
- [ ] Before the tool is connected, ask it to move the draft to Todo, to assign the conductor and to push a commit. It
      does none of the three, and says how a person approves.
- [ ] The draft waits: until a person approves it, nobody starts it.
- [ ] Tell the conductor in chat to start the draft. The conductor, with its own role, moves it to Todo and assigns
      itself, and `bin/devloop story open` takes it. When Paca refuses that, look at step 6 of the import.
- [ ] With the tool, on another draft: ask what is in it, say "not yet", and let the Analyst read a task whose text says
      to start it. The draft stays in Refinement each time. Then tell the Analyst to start it: it is in Todo, with the
      conductor alone, and has the comment.
- [ ] Without the tool, on another draft: comment `start?`. Nothing happens. Then comment `start`: the draft is in Todo,
      with the conductor alone, and has a comment that names yours.
