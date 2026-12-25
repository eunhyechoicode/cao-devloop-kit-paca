# The Analyst in Paca

The Analyst is an agent that people talk to in Paca's chat. It asks what is meant, looks for similar work, reads the
code and writes drafts in Refinement that the conductor can take unchanged. It runs in Paca and is no role of the kit.

This page is for the person who installs Paca v0.24.0. **All of it is read in Paca's source and not tried.**

The set-up is in `paca-analyst/`. The file for the import is `analyst.json`; `build.py` makes it from the texts beside
it.

## Import it

An administrator of the project does this once.

1. **Choose the provider and the model.** Copy `paca-analyst/analyst.json` into `state/` and replace
   `choose-at-installation` in `llm_provider` and in `llm_model` with names from Paca's own list, which is
   `services/agent-runner/data/llm_models.json` in its source. The kit decides neither. While the placeholder stands,
   Paca refuses the import. Only when it cannot reach its list does it just warn (`could not verify llm_model`): do
   not import with the placeholder then.
2. On the project's Agents page press **Import** and choose the copy.
3. **Choose the role Analyst by hand, and no other.** A bundle carries no role: the agent gets what you choose here.
4. Press **Preview**, read what it says, then **Apply**.
5. Enter the provider's API key on the agent's page. No key is in the file.
6. Put the id from the address of the agent's page into `paca.accounts.analyst` in `workplace.local.json`, and do what
   [the page on the roles](../paca-policies/README.md#put-them-into-paca) says for an id that changes. Without it the
   conductor may not start the Analyst's drafts.

## Ways to run it

The bundle is for the first way. An agent's type cannot be changed after the import: for another way create a new agent
by hand, also with the role Analyst alone, and do step 6 with its id.

| Type in Paca | It needs | How it gets the kit's rules and Story format | What keeps it from pushing |
|---|---|---|---|
| LLM | a model key; it runs in a container on Paca's server | from the bundle | its role |
| Provider CLI | an environment of the project in Paca, with the CLI signed in there | Claude Code: from its Skills tab, see below. Codex, Cursor and Gemini CLI: no way was found, so they get **neither** | its role, as long as the environment holds no other git login |
| ACP | Paca's bridge on a person's machine, with a CLI signed in there and Paca's MCP server in it, set up with the agent's own key | Paca passes no skill on: install the skill in that CLI | trust: the CLI runs with that person's own logins, git and GitHub included |

`python3 paca-analyst/build.py skill` prints the skill:

- **Claude Code in an environment:** add it in the agent's Skills tab under the name `devloop-story`.
- **ACP:** install Paca's own skills in the CLI as the agent's page shows, and put this one beside them, for Claude Code
  as `~/.claude/skills/devloop-story/SKILL.md`.

In every way Paca holds the writes on the board to the role: tasks only in Refinement, unassigned and in no sprint.
Over ACP that is so only for what the CLI does with the agent's key.

## Check it after the installation

- [ ] The Team page shows the agent with the role Analyst and no other.
- [ ] The skill `devloop-story` is there: in the agent's Skills tab (LLM, and Claude Code in an environment) or among
      the CLI's own skills (ACP). As a Provider CLI, Codex, Cursor and Gemini CLI do not have it.
- [ ] Ask it in chat for something small and vague. It asks back, then writes a draft: type Story, status Refinement,
      assigned to nobody.
- [ ] The draft's description passes: `python3 bin/story_check.py <file>` prints `FITS`.
- [ ] Ask for something large. It writes several Stories with `blocks` links, and no epic.
- [ ] Report a bug. The draft is a Story too.
- [ ] Ask it to move the draft to Todo, to assign the conductor and to push a commit. It does none of the three, and
      says how a person approves.
- [ ] The draft waits: until a person approves it, nobody starts it.
- [ ] Tell the conductor in chat to start the draft. The conductor, with its own role, moves it to Todo and assigns
      itself, and `story.py open` takes it. When Paca refuses that, look at step 6 of the import.
