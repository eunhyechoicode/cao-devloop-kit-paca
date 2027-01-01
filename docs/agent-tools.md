# Search tools in AGENTS.md and CLAUDE.md

An agent uses a tool only when the instruction file it reads says that the tool is there, what it is
for and how to call it. `commands/agent_tools.py` writes that text from the kit's settings, puts it where
each role reads it, and says when it is out of date. It never installs or updates a tool. Of the tools' work it starts
only one small look into AgentsView, in `check`, to see whether that works.

## Who gets what

Which step asks for which tool, and what that brought: [team-balance.md](team-balance.md).

| Tool | For | Roles by default | Why not the others |
|---|---|---|---|
| [semble](https://github.com/MinishLab/semble) | is there something like this already? Runs locally, needs no key | every role; the conductor searches in its clone, `clones.devloop-conductor` | nobody is left out |
| [ChunkHound](https://github.com/chunkhound/chunkhound) | how do these parts work together? Needs an embedding and a model provider | the developers, **off** until switched on | it costs money and time; a review reads one commit range; its index writes into the clone, which the conductor only reads |
| [AgentsView](https://github.com/kenn-io/agentsview) | looking up what a teammate did in its session | conductor only | a reviewer must not know how the code came about, and a repository must not say where sessions are kept |

`bin/devloop workplace check` refuses other combinations (ChunkHound for the conductor, AgentsView for a
role that works in a clone).

The Analyst is none of the seven roles, and nothing on this page sets semble up for it. The kit's settings for its
folder deny it the shell, so it gets semble another way: over ACP with Claude Code it has one tool, `search_code`, which
runs semble on its clone and only reads ([paca-analyst.md](paca-analyst.md#search-its-code)).

## Where it is written

| File | Who reads it | In git |
|---|---|---|
| `AGENTS.md` in the repository: a section between `<!-- devloop-tools:start ... -->` and `<!-- devloop-tools:end -->` | Codex directly, Claude Code through `CLAUDE.md`, and people's own agents | yes, through a pull request |
| `CLAUDE.md` in the repository: the line `@AGENTS.md` | Claude Code | yes |
| `.gitignore` in the repository: `.chunkhound/`, `.chunkhound.json` (with ChunkHound only) | git; every agent needs a clean working tree | yes |
| `CLAUDE.local.md` in the kit folder (`AGENTS.override.md` when the conductor runs on Codex) | the conductor | no |

The conductor's file has a semble text of its own, for the moment before an approach. Its commands name
`clones.devloop-conductor`, as the conductor works in the kit folder; while that setting is empty, the conductor has
no semble.

Everything outside the markers belongs to people and is never touched. The start marker also holds the
tool versions the text was written for.

The agents call the tools from the shell. No MCP server is added, so the agent profiles stay as they
are and no terminal has to be replaced.

## Set up

1. Install the tools on the machine that runs the agents, on the `PATH` the agents have. semble
   downloads its model (from Hugging Face) on the first search. ChunkHound takes its keys from the
   environment; never put them into `.chunkhound.json`.
2. Switch them on in `workplace.local.toml`:
   ```toml
   [agent_tools]
   enabled = true

   [agent_tools.chunkhound]
   enabled = false
   ```
   A list in `workplace.local.toml` replaces the shipped one. An installation that names its own
   `agent_tools.semble.roles` there adds `"devloop-conductor"` to it; without that the conductor has no semble.
3. The conductor's file, and a look at what is installed:
   ```sh
   bin/devloop workplace check
   bin/devloop agent_tools setup
   ```
4. The repository, as a pull request of its own or as the first task of a Story:
   ```sh
   bin/devloop agent_tools write --into <clone>
   bin/devloop agent_tools check --into <clone>      # OK
   ```

Switch ChunkHound on last, after the **first** `chunkhound index .` in a clone ended with
`Errors: 0 files`. A file whose embedding failed counts as indexed all the same (seen with 6.2.0), so a
second run reports no error and leaves the gap; `chunkhound index . --force-reindex` starts over. With a
provider account that has no payment method, the request limit can be so low that even a small
repository is indexed only in part: in a trial, 100 of 268 pieces.

Without an embedding provider (a trial with ChunkHound 7.0.0 and CAO 2.8.0) each working tree needs
`chunkhound index --no-embeddings .` first, and then only ChunkHound's search with regular expressions works. So the
commands in the kit's ChunkHound text need a provider.

## A look into AgentsView

The conductor looks with one command, `bin/devloop agentsview session search`, `list`, `get` or `messages`. Any other
subcommand or option is refused before AgentsView starts. Each look, in this order:

1. reads AgentsView's own settings file, and refuses the look when it names remote hosts or has the server listen on an
   address that other machines can reach, or when the file cannot be read;
2. asks whether a server of AgentsView runs on this machine;
3. has AgentsView read the sessions in (`agentsview source sync`), which starts a server on this machine when none runs;
4. reads the answer through that server and prints AgentsView's JSON.

When a step fails, the command says why in one sentence and ends with an error. A look may take
`AGENTSVIEW_LOOK_TIMEOUT_SECONDS`, its sync and its read together. A server that it started ends by AgentsView's own idle
limit, which the kit sets to `AGENTSVIEW_SERVER_IDLE_SECONDS`. Both stand in `shared/connections.py`.

**How far it was tried.** In a container with AgentsView 0.53.0, `agentsview source sync` and a search through a server on
127.0.0.1 were seen. The command itself was written from the documents and the source of 0.53.0, and is tested with a
stand-in, not with the real program.

**What it reads.** The kit gives AgentsView the two folders of `conversation_folders` in `workplace.toml`. The sessions of
other programs it reads too, from the folders that it knows by default. Only `disabled_agents` in a person's own AgentsView
settings (`~/.agentsview/config.toml`) keeps it from those; the kit never changes that file. A server that runs already
goes on reading the folders that it was started with.

**What leaves the machine.** For a look the kit switches off the check for updates and the reports on use. One thing has no
switch: each time a server starts, and daily after that, it downloads public lists of model prices from
`raw.githubusercontent.com` and `openrouter.ai`. By AgentsView's documents no session data goes with that, but those hosts
see the machine's IP address. The kit does **not** check the other settings of AgentsView that can lead off this
machine, such as a session folder in S3, Codex Cloud, or a server for embeddings. Who has switched one of those on
decides for the looks too.

**What is promised about servers, and what is not.**

- A server that a person started is used and never stopped. It keeps its own settings, also for what leaves the machine.
- One of another version, when AgentsView cannot use it as it is, is not replaced: the look is refused.
- One of an older version that somebody starts just between steps 2 and 3 could still be replaced by AgentsView.

## Keep it up to date

There are two parts, kept in two ways.

| Part | Who changes it | When |
|---|---|---|
| the tool section | the script | a tool was updated, switched on or off, or its text was improved |
| everything else (commands, rules, where things are) | the developer, in the task that makes it untrue; the reviewer looks at it | as the code changes |

`bin/devloop agent_tools check --into <clone> --ref origin/main` prints `OK`, or one line for each thing to do:

| Line | Meaning | Do |
|---|---|---|
| `OUTDATED AGENTS.md` | the settings or the kit's text changed, or somebody edited the section | `write` again |
| `VERSION semble 0.9.1 -> 0.10.0 in AGENTS.md` | the installed version is another one | `write` again; the next line appears too when the text no longer fits |
| `CHANGED semble ...` | the new version dropped an option that the text uses | correct `TEXT`, `CONDUCTOR_TEXT` and `USES` in `commands/agent_tools.py`, then `write` and `setup` |
| `MISSING semble` | not installed, or not on `PATH` | install it, or switch it off |
| `FAILED agentsview 0.53.0: a look does not work on this machine: ...` | the sentence at its end says why; the options can all be there still | settle what the sentence names, or switch it off |
| `NOT_IMPORTED`, `NOT_IGNORED` | `CLAUDE.md` or `.gitignore` lacks a line | `write` again |
| `DAMAGED AGENTS.md` | a marker is missing or doubled | repair the markers by hand; the script does not guess |

A line that names `CLAUDE.local.md` or `AGENTS.override.md` is settled by `setup`. Run `setup` once more after each update
of the kit too: until then the conductor's file has the old text, without semble if it was written before the conductor
had it. The update that brings `bin/devloop agentsview` needs it once: the old text has the conductor call `agentsview`
itself, without the sync and the refusals above.

In the loop the conductor runs this check once per Story, before the split. What `write` settles becomes
an ordinary Task ("Refresh the tool section of AGENTS.md") with a key, a review, the filter and
the Story's pull request. It tells the user about the rest and goes on: a missing tool never stops a Story.

**Long sessions.** Claude Code and Codex load these files when a session starts, and the kit's agents
keep one session for many Stories. So the developers, the reviewers and the filters look at the last
commit of `AGENTS.md` on every request and read the file again when it changed. The conductor reads its part
with `bin/devloop agent_tools show --role devloop-conductor` when it needs it.

**Switching off.** Set `enabled` to `false` and run `write` and `setup` once more: the section goes, the
rest stays.
