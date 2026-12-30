# The Story format of the kit

The conductor can take a Story in this format unchanged, whoever wrote it. The title is one line that says what is there
when the Story is done. The description has these three parts, under headings with exactly these names:

```markdown
## Goal
Who needs what, and why, in two or three sentences.

## Acceptance criteria
- One point that a test or a person can check, with the result that is to be seen.
- The next one. No point has a list or a code block of its own, and nothing but the list stands in this part.

## Out of scope
What a reader could expect and will not get. When there is nothing of this kind, say so.
```

Other parts may follow under headings of their own: the docs it rests on, technical notes, what is still open. The
conductor reads them, but takes no criterion from them.

A draft that rests on code says in such a part at which commit the code was read:

```markdown
## Code that was read
Commit: <its full id, or "unknown">. The update had failed, so the code may be old.
```

The second sentence stands there only when the code could not be brought to the newest commit before it was read. A
draft without this part has the format too.

Two things belong to a Story and are not in its text:

- **The order.** When one Story needs another, link the two with `blocks`, from the one that comes first. An order that
  only a text names is not kept.
- **The size.** One Story is one pull request. With its tests and docs it stays under the merge gate's limit, which is
  `limits.max_changed_lines` in the kit's settings. The team builds a Story in two to five tasks, each one change that
  can be reviewed on its own. What needs more is several Stories.
