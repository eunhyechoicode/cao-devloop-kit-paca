"""Fills the blanks of a template, such as {{MODEL}}, from the settings: the profiles of the agents in agents/profiles/
and the policies in setup/paca_policies/. Library only."""
import os
import re
import sys
from collections import namedtuple

from shared.paca.mcp_tools import TOOLS
from shared.settings import AGENTS_WITH_ACCOUNT, PACA_NAMES, board_on, dotted
from shared.settings_check import require_valid
from shared.team.roles import Job, Lane, Provider, TeamRole, agent_name, lane_role

# A role that a person makes in Paca: the file in state/paca-policies with its policy, its name there, the agents whose
# accounts get it, and what it allows.
PacaRole = namedtuple('PacaRole', 'file name agents allows')
PACA_ROLES = (
    PacaRole('conductor.json', 'Board Write Permission', PACA_NAMES['members'][:1],
             "reads the whole project, writes docs, and creates and changes drafts and the team's tasks"),
    PacaRole('team.json', 'Board Read Permission', PACA_NAMES['members'][1:],
             "only reads the team's tasks outside Refinement"),
)


def effort_block(spec, indent=''):
    """The profile lines that set an agent's reasoning effort, or '' when it has none."""
    level = spec.get('effort')
    if not level:
        return ''
    if spec.get('provider') == Provider.CODEX:
        return f'{indent}codexConfig:\n{indent}  model_reasoning_effort: "{level}"'
    return f'{indent}claudeConfig:\n{indent}  effort: "{level}"'


def agents_as_markdown(cfg):
    """The seven agents as the rows of a Markdown table: role, model, effort."""
    return '\n'.join(f"| `{agent}` | {spec['label']} | {spec.get('effort') or 'model default'} |"
                     for agent, spec in cfg['team'].items() if agent in TeamRole)


def paca_values(cfg):
    """The values for the blanks {{PACA_TOOLS}} and {{PACA_MCP_BLOCK}} in the conductor's profile template: the tools
    for the board and the MCP server that has them, as lines of the profile. Both are '' with the board off."""
    if not board_on(cfg):
        return {'PACA_TOOLS': '', 'PACA_MCP_BLOCK': ''}
    return {'PACA_TOOLS': '\n'.join(f'  - "@paca/{tool}"' for tool in TOOLS),
            'PACA_MCP_BLOCK': f"  paca:\n    type: stdio\n    command: {cfg['kit']}/bin/devloop\n    args: [paca_mcp]"}


def policy_values(cfg):
    """The values for the blanks in setup/paca_policies/*.tmpl, such as {{PACA_PROJECT}}: the project's id and lists of
    accounts. A list of accounts has the quotes and commas but no brackets, such as "id-1", "id-2", because the template
    has the brackets: [{{TEAM_ACCOUNTS}}]."""
    ids = {agent: dotted(cfg, f'paca.accounts.{agent}') for agent in AGENTS_WITH_ACCOUNT}

    def accounts(*agents):
        return ', '.join(f'"{ids[agent]}"' for agent in agents if ids[agent])
    return {'PACA_PROJECT': dotted(cfg, 'paca.project_id', ''),
            'CONDUCTOR_ACCOUNT': accounts(TeamRole.CONDUCTOR),
            'TEAM_ACCOUNTS': accounts(*PACA_NAMES['members']),
            'DRAFT_ACCOUNTS': accounts(TeamRole.CONDUCTOR, 'analyst'),
            'OTHER_ACCOUNTS': accounts(*AGENTS_WITH_ACCOUNT[1:])}


def values_for(cfg, agent):
    """The values for all blanks that a profile template or a policy may have, by the blank's name. `agent` is the
    one whose profile is filled."""
    spec = cfg['team'][agent]
    return {
        'KIT': cfg['kit'],
        'REPO': cfg['repo'],
        'OWNER_LOGIN': cfg['owner_login'],
        'BASE_BRANCH': cfg['base_branch'],
        'ROLE': agent,
        'PROFILE': agent_name(cfg['team']['name'], agent),
        'PROVIDER': spec['provider'],
        'MODEL': spec['model'],
        'MODEL_LABEL': spec['label'],
        'EFFORT_BLOCK': effort_block(spec),
        'WORKDIR': spec['workdir'],
        'CAO_TOKEN_ENV': dotted(cfg, 'cao.token_env') or 'CAO_AUTH_LOCAL_TOKEN',
        **paca_values(cfg),
        **policy_values(cfg),
        'LANE': lane_of(agent),
        'EFFORT': spec.get('effort') or 'model default',
        'TEAM_TABLE': agents_as_markdown(cfg),
    }


def template_path(cfg, agent):
    """The profile template of an agent. It has the name of the one that does the same job in the normal lane."""
    return os.path.join(cfg['kit'], 'agents', 'profiles', f"{agent.removesuffix(f'-{Lane.HARD}')}.md.tmpl")


def render(cfg, template, agent):
    with open(template) as fh:
        text = fh.read()
    values = values_for(cfg, agent)
    # A blank alone on its line that has no value (EFFORT_BLOCK of an agent without an effort, for
    # example) takes its line with it.
    text = re.sub(r'^\{\{([A-Z_]+)\}\}\n', lambda m: '' if values.get(m.group(1)) == '' else m.group(0),
                  text, flags=re.M)
    out = re.sub(r'\{\{([A-Z_]+)\}\}', lambda m: values.get(m.group(1), m.group(0)), text)
    left = re.findall(r'\{\{[A-Z_]+\}\}', out)
    if left:
        sys.exit(f'LEFT {sorted(set(left))} in {template}')
    return re.sub(r'\n{3,}', '\n\n', out)


def lane_of(agent):
    return Lane.HARD if agent in [lane_role(job, Lane.HARD) for job in Job] else Lane.NORMAL


def write_policies(cfg):
    """Fill the templates in setup/paca_policies/. Nothing is sent to Paca: a person puts the files there."""
    require_valid(cfg)
    needed = ['project_id'] + [f'accounts.{agent}' for agent in PACA_NAMES['members']]
    empty = [f'paca.{name}' for name in needed if not dotted(cfg, f'paca.{name}')]
    if empty:
        sys.exit(f"configuration_error: empty: {', '.join(empty)}")
    out = os.path.join(cfg['state_dir'], 'paca-policies')
    os.makedirs(out, exist_ok=True)
    for role in PACA_ROLES:
        text = render(cfg, os.path.join(cfg['kit'], 'setup', 'paca_policies', f'{role.file}.tmpl'),
                      TeamRole.CONDUCTOR)
        with open(os.path.join(out, role.file), 'w') as fh:
            fh.write(text)
        print(f'WROTE {os.path.join(out, role.file)}')
        print(f'  role: {role.name}')
        print(f"  accounts: {', '.join(agent_name(cfg['team']['name'], agent) for agent in role.agents)}")
        print(f'  allows: {role.allows}')
