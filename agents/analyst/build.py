#!/usr/bin/env python3
"""Puts the Analyst's set-up together from the texts beside this file.

  devloop analyst           writes analyst.json, the file for Paca's import
  devloop analyst skill     prints the skill devloop-story, for a CLI that does not get it from Paca

Change the texts and run it again; never change analyst.json by hand. story-format.md is the only place of the Story
format. rules.md is in the bundle twice, as the agent's instructions and in the skill, because an agent that runs a CLI
has no instructions in Paca.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OPEN = 'choose-at-installation'     # no provider and no model of Paca has this name, so the import refuses it


def read(name):
    with open(os.path.join(HERE, name), encoding='utf-8') as fh:
        return fh.read().strip()


def skill():
    return read('skill.md').replace('{{RULES}}', read('rules.md')).replace('{{STORY_FORMAT}}', read('story-format.md'))


def bundle():
    spec = {'name': 'Analyst', 'handle': 'analyst', 'agent_type': 'llm', 'llm_provider': OPEN, 'llm_model': OPEN,
            'system_prompt': read('rules.md'), 'skills': [{'name': 'devloop-story', 'content': skill()}]}
    return {'schema': 'paca.config/v1', 'resources': [{'key': 'agent/analyst', 'kind': 'agent', 'spec': spec}]}


def main():
    if sys.argv[1:] == ['skill']:
        print(skill())
    elif sys.argv[1:]:
        sys.exit('usage: devloop analyst [skill]')
    else:
        with open(os.path.join(HERE, 'analyst.json'), 'w', encoding='utf-8') as out:
            out.write(json.dumps(bundle(), indent=2, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
