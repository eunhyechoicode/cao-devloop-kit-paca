#!/usr/bin/env python3
"""Task records in the repository: one folder per Story, written by the developer just after
the Story's pull request opens, from the conductor's Story record and the review reports.

  devloop story_doc write --story KEY --pr N --into DIR   write or refresh the Story's folder and the index
  devloop story_doc check --story KEY --into DIR          exit 0 when every "What changed" is written,
                                                          every page exists, nothing leaks and no stopped
                                                          write has left a file

Settings (workplace.toml `doc_tasks`): `enabled`, `dir` (default `doc-tasks`), `board_links` (default
false; true links the Story and its tasks to Paca, which puts Paca's address into the repository).

Layout, inside the repository at DIR:

  doc-tasks/
    README.md                           the index: one row per Story
    DEV-35-refund-and-points-summary/   <STORY>-<slug>, the Story branch without `story/`
      README.md                         the Story: pull request, why, acceptance criteria,
                                        work items, everything the reviews found
      DEV-36.md                         one page per Task or Bug: what changed, review history,
      DEV-37.md                         and every review report in full (a person's task
                                        gets a short page that points to the board)

Writing again is safe and expected: a Bug found while the pull request is open changes the
record, and the gate holds until the pages cover every work item.

Everything except "What changed" comes from state/ (keys, commits, verdicts, rounds, findings,
reports), so the pages are facts, not a model's retelling. "What changed" is written by the
developer between the two markers below and is kept when the folder is written again.

Exit codes: 0 ok, 1 check failed, 2 a page would leak (nothing written for that page).
"""
import argparse
import sys

from commands.task_records.save_and_check import do_check, do_write
from shared.settings import load
from shared.story.records import read_record


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    w = sub.add_parser('write')
    w.add_argument('--story', required=True)
    w.add_argument('--pr', type=int)
    w.add_argument('--into', default='.')
    c = sub.add_parser('check')
    c.add_argument('--story', required=True)
    c.add_argument('--into', default='.')
    args = ap.parse_args()
    cfg = load()
    story = read_record(cfg, args.story)
    if args.cmd == 'write':
        sys.exit(do_write(cfg, story, args.pr or story.get('pr'), args.into))
    sys.exit(do_check(cfg, story, args.into))
