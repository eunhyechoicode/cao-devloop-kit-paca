#!/usr/bin/env bash
# Make one clone of the repository for each working agent (a developer, a reviewer and a filter in
# each lane) and one for the conductor to read, each with the owner's commit identity. Existing
# clones are left as they are. Two roles may share a clone: give them the same path.
# With ChunkHound switched on, its index is made in the clones too, or brought up to date.
set -euo pipefail
KIT="$(cd "$(dirname "$0")/.." && pwd)"
W=(python3 "$KIT/bin/devloop" workplace get)
REPO="$("${W[@]}" repo)"; OWNER="$("${W[@]}" owner_login)"
EMAIL="${DEVLOOP_GIT_EMAIL:-$(gh api "users/$OWNER" --jq '"\(.id)+\(.login)@users.noreply.github.com"')}"
for role in $("${W[@]}" clones | python3 -c 'import json, sys; print(*json.load(sys.stdin))'); do
  dir="$("${W[@]}" "clones.$role")"
  if [ -z "$dir" ]; then echo "SKIP $role: clones.$role is empty"; continue; fi
  if [ -d "$dir/.git" ]; then echo "KEEP $role $dir"; continue; fi
  mkdir -p "$(dirname "$dir")"
  gh repo clone "$REPO" "$dir" -- --quiet
  git -C "$dir" config user.name "$OWNER"
  git -C "$dir" config user.email "$EMAIL"
  echo "CLONED $role $dir"
done
python3 "$KIT/bin/devloop" agent_tools index || true     # the clones are made, whatever becomes of the index
