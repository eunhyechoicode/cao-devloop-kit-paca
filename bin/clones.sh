#!/usr/bin/env bash
# Make one clone of the repository per working agent (developer, task reviewer, Codex reviewer),
# each with the owner's commit identity. Existing clones are left as they are.
set -euo pipefail
KIT="$(cd "$(dirname "$0")/.." && pwd)"
W="python3 $KIT/bin/workplace.py get"
REPO="$($W repo)"; OWNER="$($W owner_login)"
EMAIL="${DEVLOOP_GIT_EMAIL:-$(gh api "users/$OWNER" --jq '"\(.id)+\(.login)@users.noreply.github.com"')}"
for role in developer task_reviewer codex_reviewer; do
  dir="$($W "clones.$role")"
  if [ -d "$dir/.git" ]; then echo "KEEP $role $dir"; continue; fi
  mkdir -p "$(dirname "$dir")"
  gh repo clone "$REPO" "$dir" -- --quiet
  git -C "$dir" config user.name "$OWNER"
  git -C "$dir" config user.email "$EMAIL"
  echo "CLONED $role $dir"
done
