# The Analyst in Paca

The Analyst is an agent that people talk to in Paca's chat. It asks what is meant, looks for similar work, reads the
code and writes drafts in Refinement that the conductor can take unchanged. It runs in Paca and is no role of the kit.

This page is for the person who installs Paca v0.24.0. **Seen on a real Paca:** an Analyst over ACP that was made by
hand, its chat, its drafts, and that it refused to start one. That was with the kit as it was before its code was put
in order (up to 274e7ce); the present code was tested with stand-ins only and has not run yet as an installed kit with a
real Paca and a real CAO. **Not tried:** the import from the bundle, the ways LLM and Provider CLI, and
[the start of a draft](#let-it-start-a-draft-that-you-approve) by the tool or by a comment. The rest of this page is read
in Paca's source and not tried either, but for [the clone that stays at the newest
commit](#keep-its-code-at-the-newest-commit): that section says for itself what was tried.
[One table](paca.md#what-was-tried-on-a-real-paca-and-what-was-not) has all parts of the kit.

The set-up is in `agents/analyst/`. The file for the import is `analyst.json`; `bin/devloop analyst` makes it from
the texts beside it.

## Import it

An administrator of the project does this once.

1. **Choose the provider and the model.** Copy `agents/analyst/analyst.json` into `state/` and replace
   `choose-at-installation` in `llm_provider` and in `llm_model` with names from Paca's own list, which is
   `services/agent-runner/data/llm_models.json` in its source. The kit decides neither. While the placeholder stands,
   Paca refuses the import. Only when it cannot reach its list does it just warn (`could not verify llm_model`): do
   not import with the placeholder then. In the same copy change the agent's `name` from `Analyst` to
   `<team.name>-analyst`: this is what its account is called, and `bin/devloop workplace names` prints it.
2. On the project's Agents page press **Import** and choose the copy.
3. **Choose the role Analyst by hand, and no other.** It is Paca's own role and keeps its name. A bundle carries no
   role: the agent gets what you choose here.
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
| ACP | Paca's bridge on a person's machine, with a CLI signed in there and Paca's MCP server in it, set up with the agent's own key. With Claude Code also [a clone that stays at the newest commit](#keep-its-code-at-the-newest-commit) | Paca passes no skill on: install the skill in that CLI | trust: the CLI runs with that person's own logins, git and GitHub included |

`bin/devloop analyst skill` prints the skill:

- **Claude Code in an environment:** add it in the agent's Skills tab under the name `devloop-story`.
- **ACP:** install Paca's own skills in the CLI as the agent's page shows, and put this one beside them, for Claude Code
  as `~/.claude/skills/devloop-story/SKILL.md`.

In every way Paca holds the writes on the board to the role: tasks only in Refinement, unassigned and in no sprint.
Over ACP that is so only for what the CLI does with the agent's key.

## Keep its code at the newest commit

This is for ACP with Claude Code. A hook, a command that Claude Code runs by itself, updates the Analyst's clone of the
repository before each message of a person. For the other two ways Paca prepares the code itself: do not use
`analyst_clone make` there, no hook of the kit runs. In every way an Analyst that has the kit's rules and Story
format, see the table above, names the commit that was read in a draft that rests on code, or writes `unknown` when it
does not know it.

### Switch it on

1. **The machine of the Analyst's Claude Code** needs a clone of this kit, the Python that
   [.tool-versions](../.tool-versions) names, and access to the repository that works without a question: the update
   never asks for a password. For [the search](#search-its-code) it also needs the program
   [semble](https://github.com/MinishLab/semble), on the `PATH` of your shell and of Claude Code. The kit does not
   install it.
2. **Make the folder**, outside every git repository, as Claude Code would read that one's local settings too:

   ```sh
   bin/devloop analyst_clone make --repository ADDRESS --folder PATH
   ```

   It writes Claude Code's project settings and `.mcp.json`, the entry of the search, at the top of the folder and
   clones into `clone/`. It refuses a folder with something in it, and a path with `${` in it. Nobody works in the
   clone: the update throws local changes and extra files away.

   Then it starts semble once, which loads its model from the web. This has no time limit. When semble is missing or the
   load fails, a line `NOT LOADED ...` says why, and the folder is made all the same, but its search does not work. Put
   the reason right, remove the folder and make it again.
3. **Start the Analyst's Claude Code in that folder**, which over ACP means: start Paca's bridge there.
4. **Install the skill `devloop-story` again** if the CLI has an older one. Its rules say what to do with the hook's
   line and when to search.

Before each message the hook brings the clone to the newest commit of the origin's default branch and gives the Analyst
one line: the commit and the branch, or that the code may be old and, when it can be read, the commit it is from. A
failed update stops no message. Two chats at once wait for each other; the [time limits](connections.md) hold for that
too. The Analyst gets no git and does not choose the branch.

**When the kit or its Python moves to another path**, the commands of the hook and of the search are wrong: no line
comes, and the search does not start. Remove the folder and make it again with the same command: `make` fills an empty
folder that is there, and refuses one with something in it.

**Do the same with a folder that was made before the kit had the search**: the update still works there, but the search
is missing. Do it also when `make` was interrupted while semble loaded its model: such a folder is not complete, and
neither the update nor the search works in it.

### Search its code

The Analyst has one tool for this, `search_code`, from the MCP server `devloop-search`, which Claude Code starts. It
exists only for ACP with Claude Code, in a folder that `make` made. The tool runs semble on the clone and only reads.

| It can | It cannot |
|---|---|
| find places in `clone/` by what the code does, such as "retry a failed job" | search another folder or an address, or take an option: it takes the text alone, of up to 500 characters |
| answer with up to 5 places, each with its path, its lines and the first 10 of them at most | search the documents: semble is asked for code only |
| wait for an update of the clone, so that no file changes during a search | give a place in a file with the name of a key file, or one behind a link. A key inside an ordinary file it does not notice |
| say why it failed, and that the Analyst goes on with its own search | load anything from the web, or go on beyond its [time limit](connections.md) |

A place is a hint: the Analyst's rules tell it to read the file before it relies on it.

semble keeps its index and its model in the home folder of the user that runs Claude Code, not in the Analyst's folder.
Run `make` as that user. Removing the Analyst's folder leaves both there.

By Claude Code's documentation, which was read and not tried, the permission for the tool counts only once a person has
trusted the folder, in the question that Claude Code asks when it is started there in a terminal. Until then it may ask
before a search. If it does, start `claude` once in that folder and accept.

### Check it

Run this as the user and with the environment of the Analyst's Claude Code. It only reads:

```sh
bin/devloop analyst_clone check --folder PATH
```

It prints `OK ...`, or a line for each finding and then `FOUND` with their number, with exit status 1. The first word
says where to look:

| First word | What it finds |
|---|---|
| `USER`, `LOCAL`, `MANAGED` | a hook in these settings, or a switch there that turns the kit's hook or its limits off; also what turns the server of the search off, or a rule that denies its tool or asks before it; `LOCAL` also a git repository around the folder |
| `PROJECT` | the same in the folder's own settings, and there also a limit or the kit's hook that is missing or changed, or a hook whose Python is gone. For the search: a `.mcp.json` that is missing or changed or whose Python is gone, and settings that do not allow just this server and this one tool |
| `PLUGIN` | each plugin that would be loaded, as it may bring hooks. Turn it off for this folder, or accept the finding |

Then try it in chat:

1. After a merge, ask about what was merged. The Analyst knows it, and names the new commit when you ask for it.
2. Take the origin out of reach, but not the network, which the model needs: note the address that
   `git -C PATH/clone remote get-url origin` prints, and run
   `git -C PATH/clone remote set-url origin https://origin.invalid/x.git`. Ask about the code: the Analyst says first
   that it may be old, and from which commit it is. Then set the address that you noted:
   `git -C PATH/clone remote set-url origin ADDRESS`.

### What the check cannot see

The kit cannot keep these out of the session, and its check does not name them:

- what the command line and its environment bring: `--settings`, `--plugin-dir`, `--plugin-url`, `--add-dir`,
  `CLAUDE_CODE_PLUGIN_DIRS`;
- hooks, plugins and managed settings of a program that starts Claude Code through the Agent SDK. Whether the ACP
  adapter brings any was not looked at;
- settings from a server, a macOS configuration profile or a policy helper;
- hooks in the head of a skill's or a subagent's file, also of the skills in the clone's own `.claude/`;
- the plugins built into Claude Code, and a synced plugin that an organization requires;
- a Python in the hook that is there but older than `.tool-versions` allows. No line comes then;
- `statusLine`, `apiKeyHelper` and the like, which run commands and are no hooks;
- some things that keep the search from working: an `allowedMcpServers` without this server, a `deniedMcpServers` that
  names it by its command, a `managed-mcp.json`, and what the user's `~/.claude.json` holds;
- whether semble and its model are there: the check does not start semble.

### What the settings deny

They give the Analyst one right, [the tool `search_code`](#search-its-code), and no other. They deny the shell, writing,
the web and the reading of key files; the lists are in `commands/analyst_folder/project_settings.py`. They do
**not** cover:

- a secret under another name in another place, or a key inside an ordinary file;
- searches in full: by Claude Code's documentation the rules for reading hold for Grep and Glob only as far as it can;
- MCP servers and connectors of the person's own login, and the files that an MCP server opens itself.

### What was tried

| Where | What was seen |
|---|---|
| One machine with macOS, over ACP (`claude-agent-acp` 0.107.0), with settings made by hand | the hook ran before every message, also in an open session, and its line reached the model. With the origin out of reach the Analyst said by itself that the code may be old |
| Linux, Claude Code 2.1.358 as `claude -p`, in a folder that `make` made, with a throwaway repository | the line reached the model. A key file in the clone was refused, and the tools for the shell, writing and the web were gone. At the hook's time limit Claude Code ended the hook and its git |

**Not tried:** the made folder over ACP, with a real Paca, on macOS or with a repository on GitHub; a person who
interrupts the hook; the places of managed settings; `CLAUDE_CONFIG_DIR`; how synced plugins are stored. Only read in
Claude Code's documentation: hooks also run for scheduled tasks and for reports of background subagents, and an
interactive session needs the folder to be trusted.

**Of the search nothing was tried for real**, only with stand-ins: not with a real Claude Code, in a terminal or over
ACP; not with the real semble and the load of its model; and not whether Claude Code starts the server and uses the tool
without a question.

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
- [ ] When the Analyst has the kit's rules and Story format: ask for a draft that rests on code. It has the part
      `Code that was read`, with the commit or `unknown`.
- [ ] With [the clone that stays at the newest commit](#check-it): `bin/devloop analyst_clone check --folder PATH`
      prints `OK`, or only findings that you accept, and both trials in chat go as they are described there.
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
