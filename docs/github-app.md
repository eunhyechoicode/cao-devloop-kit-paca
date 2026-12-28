# The GitHub App: a second identity without a second account

GitHub never lets the author of a pull request approve it. With one person and one GitHub
account, every agent would act as that one account, so a branch rule such as "one approving
review" could never be met, and nothing on GitHub would show *who* reviewed what.

The kit uses two identities instead:

| Identity | Used by | Does |
|---|---|---|
| **Your account** (`gh` CLI) | developer agent, merge gate | pushes the Story branch, opens the pull request, arms auto-merge |
| **The kit's GitHub App** (`<app-slug>[bot]`) | the reviewers, the filters, conductor, devloop-pr-watch | task review commit statuses, the `codex/build-test`, `fable/final-review` and `devloop/merge-policy` check runs, the acceptance review (approve or request changes), the review record comment, direct alerts to you |

Branch protection then means something: GitHub itself refuses to merge until the App has
approved the current head and every required check is green.

## Permissions at a glance

Repository permissions (everything else stays *No access*):

| Permission | Access | Used for | Without it |
|---|---|---|---|
| Checks | Read and write | the `codex/build-test`, `fable/final-review` and `devloop/merge-policy` check runs | `bin/devloop verdict pr` / `final` fail with 403 |
| Commit statuses | Read and write | `devloop/review`, `devloop/review-filter` on each task commit | `bin/devloop verdict task` fails with 403 |
| Contents | **Read and write** | only so GitHub *counts* the App's approval (see below); the kit never pushes as the App | the approval shows on the pull request, but GitHub still says `REVIEW_REQUIRED` and the merge stays blocked |
| Issues | Read and write | the review record comment, direct alerts to you | no review record, no alerts to you |
| Pull requests | Read and write | the acceptance review (approve / request changes), reading pull requests | `bin/devloop verdict final` fails with 403 |
| Metadata | Read-only | required by GitHub for every App | — |

Account permissions: none. Webhook: off. Events: none (devloop-pr-watch polls).

**Why Contents needs write.** Branch protection requires "approving reviews from people with
write permissions in the repository" (GitHub docs, *About protected branches*). An App with
Contents read-only can still submit an approving review; GitHub shows it, but does not count it.
The merge gate reports this as `HOLD approval_not_counted`, and devloop-pr-watch as `approval_not_counted`.

## 1. Create the App

Profile picture → **Settings** → **Developer settings** → **GitHub Apps** → **New GitHub App**.

| Field | Value |
|---|---|
| GitHub App name | anything unique, for example `yourname-devloop`. The bot login becomes `<slug>[bot]`. |
| Homepage URL | any full URL; your repository is fine |
| Callback URL, Setup URL | leave empty |
| Webhook → **Active** | **uncheck it**: no webhook URL is needed, nothing has to reach your machine |
| Repository permissions | as in the table above |
| Where can this GitHub App be installed? | **Only on this account** |

Then **Create GitHub App**.

On the App's settings page:

- Note the **App ID** shown there. It is not secret.
- Create a private key under **Credentials** → **Key pairs** → **New key**. On older pages this
  is **Private keys** → **Generate a private key**. The browser downloads a `.pem` file. This
  file *is* the App's password: keep it out of every repository, chat and document.

## 2. Install it on the repository

The App's settings page → **Install App** → **Install** next to your account →
**Only select repositories** → pick the repository → **Install**.

## 3. Changing permissions later

Adding a permission to an App that is already installed does **not** take effect at once. GitHub
emails the account that installed it, and the new permissions apply only after that account
accepts them. In this case that is you.

1. App owner: the App's settings page → **Permissions & events** → change → **Save changes**.
2. Installer (you again): accept the request, either from the email or from profile picture →
   **Settings** → **Applications** → **Installed GitHub Apps** → **Configure** next to the App.
3. Check: `bin/devloop gh_app whoami` lists the installation's current permissions.

Removing a permission applies at once.

After the change, an open pull request that was already armed can stay open even though it is
now mergeable. Auto-merge is re-checked only on events in the pull request. devloop-pr-watch reports
`armed_not_merging` after one interval, and `bin/devloop merge_gate --story KEY --rearm` merges it.

## 4. Tell the kit

Copy the key to the CAO host, readable only by you, and point `workplace.local.toml` at it:

```sh
mkdir -p -m 700 ~/.config/devloop
install -m 600 ~/Downloads/<app>.private-key.pem ~/.config/devloop/github-app.private-key.pem
```

```toml
[github_app]
app_id = "1234567"
private_key_path = "~/.config/devloop/github-app.private-key.pem"
```

Check it:

```sh
bin/devloop gh_app whoami     # repo, bot login, installation, token expiry, permissions
```

The kit signs a short-lived JWT with `openssl`, exchanges it for an installation token (one hour),
and caches that token in `state/gh-app-token.json` with mode 600. Neither is ever printed.

## 5. Protect the base branch

With the App in place, require it. Example for `main` (needs a public repository, or GitHub Pro/Team
for private ones):

```sh
gh api -X PUT repos/<owner>/<repo>/branches/main/protection --input - <<'JSON'
{
  "required_status_checks": { "strict": false, "contexts": ["test", "codex/build-test", "fable/final-review"] },
  "enforce_admins": true,
  "required_pull_request_reviews": { "dismiss_stale_reviews": true, "required_approving_review_count": 1 },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
gh repo edit <owner>/<repo> --enable-auto-merge --enable-squash-merge --delete-branch-on-merge
```

- `test` is the CI job name in the repository's workflow; use your own.
- `dismiss_stale_reviews` makes every new push need a fresh approval, so an approval always
  belongs to the head it judged.
- `enforce_admins` keeps the rules on for you too: nothing reaches `main` without a pull request.

## 6. Pull requests that need a person

Most pull requests merge without one. Two kinds wait for a person's approval: more than
`limits.max_changed_lines` changed lines, and any pull request an approver marks with the label
`human-approval`. To use this:

1. **Name the approvers** in `workplace.local.toml`: GitHub logins of people with write access.
   Not the account the agents use: it is the author, and GitHub does not let an author approve.

   ```toml
   [merge_policy]
   approvers = ["a-colleague"]
   ```
2. **Create the label** `human-approval` in the repository. Only an approver's setting or removing
   it counts; the gate reads who did it.
3. **Require the check** `devloop/merge-policy`, and accept it only from the App:

   ```sh
   gh api -X PATCH repos/<owner>/<repo>/branches/main/protection/required_status_checks --input - <<'JSON'
   { "strict": false, "checks": [
       { "context": "test" },
       { "context": "codex/build-test", "app_id": 1234567 },
       { "context": "fable/final-review", "app_id": 1234567 },
       { "context": "devloop/merge-policy", "app_id": 1234567 } ] }
   JSON
   ```

   `app_id` is the App ID from step 1. The merge gate sets this check on each head when it runs:
   green when no exception applies or the person approved that commit, running while it waits. A
   later commit has no such check, so GitHub cannot merge it on an earlier approval. From then on
   every pull request needs the check, so nothing merges past the gate.

The approval has to be a GitHub review (**Approve**) of the newest commit. A new commit, a
dismissed approval or a change request makes the pull request wait again. It lifts only the
exception: failed checks, missing reviews and conflicts still hold.

Without approvers a too large pull request stops with `ESCALATE_SIZE`. With approvers but without
the required check, such a pull request is never armed (`HOLD policy_check_not_required`).

devloop-pr-watch sees a withdrawn approval or a new label at its next pass, up to five minutes later. If
the pull request was already armed, it can merge in between. A person who wants to stop a merge at
once uses **Request changes** or **Disable auto-merge** on the pull request. The kit does not arm
that commit again until the user has said so.

## Troubleshooting

| You see | Cause | Fix |
|---|---|---|
| `bin/devloop gh_app whoami` fails with 401 | wrong App ID, or a key from another App | check `app_id`, generate a new key |
| 404 for the installation | the App is not installed on this repository | step 2 |
| 403 "Resource not accessible by integration" | a permission is missing | step 3 for the row in the table above |
| approval shown, `reviewDecision` = `REVIEW_REQUIRED` | Contents is read-only | Contents → Read and write, then accept (step 3) |
| permission changed, nothing changed | the new permissions were not accepted | step 3, item 2 |
| approved, all checks green, armed, still open | auto-merge missed the change | `bin/devloop merge_gate --story KEY --rearm` (devloop-pr-watch asks the conductor to) |
| `devloop/merge-policy` never appears | the merge gate has not reached `ARM` or `WAIT_HUMAN_APPROVAL` on this head | run `bin/devloop merge_gate --story KEY --arm` and read its answer |
| a required check never appears | the check name differs from the protection context | use the exact names: `codex/build-test`, `fable/final-review`, your CI job |

Check what GitHub thinks of the approval:

```sh
gh pr view <n> -R <owner>/<repo> --json reviewDecision,mergeStateStatus
```
