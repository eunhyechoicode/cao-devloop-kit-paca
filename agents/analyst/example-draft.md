## Goal
People who run several projects lose track of what changed while they were away. They need one page with yesterday's
changes, so that they do not open every project in the morning.

## Acceptance criteria
- The page "Yesterday" lists every task that changed status on the day before, with its project, its old and its new
  status.
- A person sees only tasks of projects that they are a member of.
- With no change on that day the page says "Nothing changed yesterday".
- The day begins and ends at midnight in the time zone of the person's profile.

## Out of scope
- An e-mail with the same list.
- Other days than the one before.

## Technical notes
The status changes are in the activity log already; no new table is needed. Read in the code, not tried.

## Code that was read
Commit: 3f9c1e7a5b2d8046c7e1f0a94d6b83257ce0a1d9. The update had failed, so the code may be old.

## Open questions
None.
