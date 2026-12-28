# Search tools in AGENTS.md and CLAUDE.md

An agent uses a tool only when the instruction file it reads says that the tool is there, what it is
for and how to call it. `commands/agent_tools.py` writes that text from the kit's settings, puts it where
each role reads it, and says when it is out of date. It never installs, updates or runs a tool.

## Who gets what

Which step asks for which tool, and what that brought: [team-balance.md](team-balance.md).

| Tool | For | Roles by default | Why not the others |
|---|---|---|---|
| [semble](https://github.com/MinishLab/semble) | is there something like this already? Runs locally, needs no key | the developers, the reviewers and the filters | the conductor reads its clone file by file, for one task at a time |
| [ChunkHound](https://github.com/chunkhound/chunkhound) | how do these parts work together? Needs an embedding and a model provider | the developers, **off** until switched on | it costs money and time; a review reads one commit range |
| [AgentsView](https://github.com/kenn-io/agentsview) | looking up what a teammate did in its session | conductor only | a reviewer must not know how the code came about, and a repository must not say where sessions are kept |

`bin/devloop workplace check` refuses other combinations (a search tool for the conductor, AgentsView for a
role with a clone).

## Where it is written

| File | Who reads it | In git |
|---|---|---|
| `AGENTS.md` in the repository: a section between `<!-- devloop-tools:start ... -->` and `<!-- devloop-tools:end -->` | Codex directly, Claude Code through `CLAUDE.md`, and people's own agents | yes, through a pull request |
| `CLAUDE.md` in the repository: the line `@AGENTS.md` | Claude Code | yes |
| `.gitignore` in the repository: `.chunkhound/`, `.chunkhound.json` (with ChunkHound only) | git; every agent needs a clean working tree | yes |
| `CLAUDE.local.md` in the kit folder (`AGENTS.override.md` when the conductor runs on Codex) | the conductor | no |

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
| `CHANGED semble ...` | the new version dropped an option that the text uses | correct `TEXT` and `USES` in `commands/agent_tools.py`, then `write` |
| `MISSING semble` | not installed, or not on `PATH` | install it, or switch it off |
| `NOT_IMPORTED`, `NOT_IGNORED` | `CLAUDE.md` or `.gitignore` lacks a line | `write` again |
| `DAMAGED AGENTS.md` | a marker is missing or doubled | repair the markers by hand; the script does not guess |

A line that names `CLAUDE.local.md` is settled by `setup`.

In the loop the conductor runs this check once per Story, before the split. What `write` settles becomes
an ordinary Task ("Refresh the tool section of AGENTS.md") with a key, a review, the filter and
the Story's pull request. It tells the user about the rest and goes on: a missing tool never stops a Story.

**Long sessions.** Claude Code and Codex load these files when a session starts, and the kit's agents
keep one session for many Stories. So the developers, the reviewers and the filters look at the last
commit of `AGENTS.md` on every request and read the file again when it changed. The conductor reads its part
with `bin/devloop agent_tools show --role devloop-conductor` when it needs it.

**Switching off.** Set `enabled` to `false` and run `write` and `setup` once more: the section goes, the
rest stays.
