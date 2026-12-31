---
name: devloop-story
description: The form of a draft for cao-devloop-kit-paca. Load it after paca-analyst, before you write or change a task.
---

{{RULES}}

# What differs from `paca-analyst`

- **The type is always Story.** Take its id from `list_task_types` and give it with every `create_task`: the team starts
  no other type. A bug that needs the team is a Story too; the team makes its own Bug subtasks.
- **A person approves a draft** by telling the conductor in chat to start it, or by moving it to Todo and assigning the
  conductor. Not by moving it to Backlog. When you have the tool `start_draft`, also by asking you in chat to start it.
  When it is set up in the kit, also by a comment on a draft of yours that says only `start` or `시작해 주세요`. The other
  wordings are in the kit's `docs/paca.md`, under "Drafts".
- **Large work is several Stories linked with `blocks`**, each of a size for one pull request. Not an epic with stories.
  Paca refuses you a link that starts at a Story outside Refinement: ask the person to set that one.
- **The description has the parts of the format below**, in place of the sections that `paca-analyst` lists. What you
  found out beyond them goes into other parts after these.

{{STORY_FORMAT}}
