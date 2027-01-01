"""Which roles have which search tool, by `agent_tools` and `clones` in the settings. Library only."""
from shared.settings import TOOL_ROLES, agent_tools_on
from shared.team.roles import TeamRole

CONDUCTOR_NEEDS_CLONE_FOR = ('semble', 'chunkhound')    # it works in the kit's folder, and searches in its clone


def conductor_has_no_clone_for(cfg, tool):
    """True when the conductor would search in its clone with this tool, and the settings name no clone."""
    return tool in CONDUCTOR_NEEDS_CLONE_FOR and not cfg['clones'][TeamRole.CONDUCTOR]


def tools_for(cfg, roles):
    """[(tool, the roles among `roles` that have it)], in a fixed order."""
    out = []
    for tool in TOOL_ROLES:
        spec = (cfg.get('agent_tools') or {}).get(tool) or {}
        have = [r for r in roles if r in (spec.get('roles') or [])]
        if conductor_has_no_clone_for(cfg, tool):
            have = [r for r in have if r != TeamRole.CONDUCTOR]
        if agent_tools_on(cfg) and spec.get('enabled') and have:
            out.append((tool, have))
    return out
