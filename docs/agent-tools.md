# Search tools in AGENTS.md and CLAUDE.md

An agent uses a tool only when the instruction file it reads says that the tool is there, what it is
for and how to call it. `commands/agent_tools.py` writes that text from the kit's settings, puts it where
each role reads it, and says when it is out of date. It never installs or updates a tool. Of the tools' work it starts
only one small look into AgentsView, in `check`, to see whether that works, and [ChunkHound's index](#chunkhounds-index).

## Who gets what

Which step asks for which tool, and what that brought: [team-balance.md](team-balance.md).

| Tool | For | Roles by default | Why not the others |
|---|---|---|---|
| [semble](https://github.com/MinishLab/semble) | is there something like this already? Runs locally, needs no key | every role; the conductor searches in its clone, `clones.conductor` | nobody is left out |
| [ChunkHound](https://github.com/chunkhound/chunkhound) | how do these parts work together? Needs an embedding and a model provider | every role, **off** until switched on, as it costs money and time; the conductor asks about its clone, `clones.conductor` | nobody is left out |
| [AgentsView](https://github.com/kenn-io/agentsview) | looking up what a teammate did in its session | conductor only | a reviewer must not know how the code came about, and a repository must not say where sessions are kept |

`bin/devloop workplace check` refuses other combinations (AgentsView for a role that works in a clone).

The Analyst is none of the seven roles, and nothing on this page sets semble up for it. The kit's settings for its
folder deny it the shell, so it gets semble another way: over ACP with Claude Code it has one tool, `search_code`, which
runs semble on its clone and only reads ([paca-analyst.md](paca-analyst.md#search-its-code)).

## Where it is written

| File | Who reads it | In git |
|---|---|---|
| `AGENTS.md` in the repository: a section between `<!-- devloop-tools:start ... -->` and `<!-- devloop-tools:end -->` | Codex directly, Claude Code through `CLAUDE.md`, and people's own agents | yes, through a pull request |
| `CLAUDE.md` in the repository: the line `@AGENTS.md` | Claude Code | yes |
| `.gitignore` in the repository: `.chunkhound/`, `.chunkhound.json` (with ChunkHound only) | git; every agent needs a clean working tree | yes |
| the exclude file of each clone with ChunkHound, `.git/info/exclude`: the same two lines, written before its index is made | git, in that clone alone | no |
| `CLAUDE.local.md` in the kit folder (`AGENTS.override.md` when the conductor runs on Codex) | the conductor | no |

The conductor's file has texts of its own for semble, for the moment before an approach, and for ChunkHound, before a
split or an approach. Their commands name `clones.conductor`, as the conductor works in the kit folder; while
that setting is empty, the conductor has neither.

Everything outside the markers belongs to people and is never touched. The start marker also holds the
tool versions the text was written for.

The agents call the tools from the shell. No MCP server is added, so the agent profiles stay as they
are and no terminal has to be replaced.

## Set up

1. Install the tools on the machine that runs the agents, on the `PATH` the agents have. semble
   downloads its model (from Hugging Face) on the first search. For ChunkHound set up
   [a provider](#a-provider-for-chunkhound) too, before you switch it on.
2. Switch them on in `workplace.local.toml`; for ChunkHound write `true`:
   ```toml
   [agent_tools]
   enabled = true

   [agent_tools.chunkhound]
   enabled = false
   ```
   A list in `workplace.local.toml` replaces the shipped one. An installation that names its own
   `agent_tools.semble.roles` there adds `"conductor"` to it; without that the conductor has no semble.
   One that names its own `agent_tools.chunkhound.roles` adds each role that is to have ChunkHound.
3. The conductor's file, and a look at what is installed; with ChunkHound also its index:
   ```sh
   bin/devloop workplace check
   bin/devloop agent_tools setup
   bin/devloop agent_tools index
   ```
4. The repository, as a pull request of its own or as the first task of a Story:
   ```sh
   bin/devloop agent_tools write --into <clone>
   bin/devloop agent_tools check --into <clone>      # OK
   ```

### A provider for ChunkHound

The index needs an embedding provider, and `research` also a model that writes the answer. Without the first (a trial
with ChunkHound 7.0.0 and CAO 2.8.0) only ChunkHound's search with regular expressions works, on an index made with
`--no-embeddings`, and the commands in the kit's text do not. With Voyage, in the environment that the agents have and in
the shell where you run the kit's commands:

```sh
export CHUNKHOUND_EMBEDDING__PROVIDER=voyageai
export CHUNKHOUND_EMBEDDING__MODEL=voyage-code-4
export CHUNKHOUND_EMBEDDING__RERANK_FORMAT=voyage    # without it reranking failed with HTTP 400
export CHUNKHOUND_LLM_PROVIDER=claude-code-cli       # for research: it uses Claude Code and needs no key of its own
```

The key goes into `VOYAGE_API_KEY` or `CHUNKHOUND_EMBEDDING__API_KEY`, in the environment too and never into
`.chunkhound.json`. Another provider may need `CHUNKHOUND_EMBEDDING__BASE_URL`. By its source, ChunkHound 7.0.0 reads
these places, and a later one wins: the environment, its global settings file (such as
`~/.config/chunkhound/chunkhound.json`), `.chunkhound.json` in the clone, the file that `CHUNKHOUND_CONFIG_FILE` names.

While ChunkHound is switched on, `bin/devloop workplace check` warns when

- its shell sees no provider, also when there is a key or an address, with which ChunkHound would take `openai`;
- its shell sees neither a key nor an address for the provider;
- the provider is `voyageai` and its format for reranking is not `voyage`;
- the provider is `voyageai`, with an address for reranking and the format `voyage` or `cohere`, but without a model for
  reranking: ChunkHound refuses such settings;
- the provider is another one, such as `openai`, and its format for reranking is `voyage`, or is `cohere` without a model for
  reranking: ChunkHound refuses such settings, also without an address for reranking;
- a settings file of ChunkHound cannot be read.

It asks no provider whether a key is right, and sees the environment of its own shell, which the agents may not have.
A program of your own around `chunkhound` may give the provider or the key: `bin/devloop agent_tools index` shows whether
that works. ChunkHound makes no index with embeddings without a provider, so after a line `INDEXED <clone>` the first two
warnings no longer come for that clone, until a later run of the kit's command ends because ChunkHound failed.

## ChunkHound's index

Nobody makes the first index by hand. `bin/devloop agent_tools index` makes it in each clone whose role has ChunkHound, or
brings it up to date. `setup/clones.sh` does the same at its end, and `bin/devloop team up` before it starts an agent. An
agent brings it up to date again before it asks. The command prints one line for each clone, and a fault stops nothing:

| Line | Meaning |
|---|---|
| `INDEXED <clone>` | the run ended well, and no earlier one left gaps |
| `NOT_INDEXED ...` | ChunkHound was not started, and the line says why: it is not installed, the path of the clone is empty, git would still show what it leaves, or another command of the kit makes this index now |
| `INDEX_HAS_GAPS <clone>: ...` | this run or an earlier one did not end well: files had errors, ChunkHound skipped files for its own time limit, ChunkHound failed, or it took longer than `CHUNKHOUND_INDEX_TIMEOUT_SECONDS` in `shared/connections.py` |

**Git.** The kit writes `.chunkhound/` and `.chunkhound.json` into the clone's own exclude file and commits nothing. Where git
would still show one of them, as in a repository that commits `.chunkhound.json`, it makes no index.

**Gaps.** What is missing in the index is not found, and ChunkHound takes a file whose embedding failed for indexed: a later
run neither fills the gap nor tells of it. So the kit keeps a mark in the clone's own git folder and repeats the line until
`bin/devloop agent_tools index --force-reindex` ends without a fault. That starts the index of every clone over and costs
money, so the kit never does it by itself. An agent's own `chunkhound index . --force-reindex` fills the gaps too, but does
not take the mark away. The mark goes with its clone: one that is deleted and made again in the same place starts without
it. An account without a payment method can have so low a request limit that even a small repository gets gaps: in a trial,
100 of 268 pieces were indexed.
A file that ChunkHound 7.0.0 skipped for its own time limit is a gap too: it names those on a line `Timeout: N files` and
still says `Errors: 0 files`. The kit's line says how many there are. Before the forced run, set a higher
`CHUNKHOUND_INDEXING__PER_FILE_TIMEOUT_SECONDS` in the environment, or name the file under `indexing.exclude` in
ChunkHound's settings: otherwise it is skipped again.

**What the kit does not see.** The file errors of an agent's own `chunkhound index .`, and the files that such a run skipped
for ChunkHound's own time limit.

**Two writers.** By the source of 7.0.0 the index is a DuckDB file under `.chunkhound/db/` with an exclusive lock. A second
`chunkhound index` does not wait: it ends with exit status 1. Two commands of the kit keep apart by a lock of the kit's, which
an agent's own call does not know. When a command of the kit is killed, its ChunkHound goes on and holds that lock until it
ends, at the latest when `CHUNKHOUND_INDEX_TIMEOUT_SECONDS` is over, and the index counts as one with gaps. Ctrl-C ends
ChunkHound at once.

**What leaves the machine.** Code is sent to the embedding provider, and for `research` to the provider of the model. Both can
cost money, and [the numbers of a Story](team-balance.md#what-the-numbers-mean) do not have that cost.

**How far it was tried.** In another team's container, with ChunkHound 7.0.0, a real Voyage key, `voyage-code-4` and
`claude-code-cli`: the index of a clone with 296 files took 32 seconds with 0 errors, and the search by meaning and the one
in a commit range worked. `research` worked and took 99 seconds; a limit of 110 seconds had cut off the first try. Not tried: an agent that uses
ChunkHound by itself in a Story, `codex-cli` for `research`, the two ways in which the text has an agent wait for
`research`, and the kit's own index command with the real ChunkHound: its tests use a stand-in.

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

A line that names `CLAUDE.local.md` or `AGENTS.override.md` is settled by `setup`, but not `DAMAGED`: there too a person
repairs the markers by hand. Run `setup` once more after each update
of the kit too: until then the conductor's file has the old text, without semble if it was written before the conductor
had it. The update that brings `bin/devloop agentsview` needs it once: the old text has the conductor call `agentsview`
itself, without the sync and the refusals above.

In the loop the conductor runs this check once per Story, before the split. What `write` settles becomes
an ordinary Task ("Refresh the tool section of AGENTS.md") with a key, a review, the filter and
the Story's pull request. It tells the user about the rest and goes on: a missing tool never stops a Story.

**Long sessions.** Claude Code and Codex load these files when a session starts, and the kit's agents
keep one session for many Stories. So the developers, the reviewers and the filters look at the last
commit of `AGENTS.md` on every request and read the file again when it changed. The conductor reads its part
with `bin/devloop agent_tools show --role conductor` when it needs it.

**Switching off.** Set `enabled` to `false` and run `write` and `setup` once more: the section goes, the
rest stays.
