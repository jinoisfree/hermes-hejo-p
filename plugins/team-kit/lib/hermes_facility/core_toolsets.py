"""Assemble Slack and hejo core toolsets from the employee's access declarations."""
from collections import Counter
import json
from pathlib import Path
import sys

from hermes_facility import config_assembly as config


def builtin_toolsets(home):
    """Use the core shipped with the selected interpreter or the installed checkout."""
    workspace = Path(sys.executable).absolute().parent.parent.parent / "workspace"
    for source in (workspace, Path(home) / "hermes-agent"):
        if (source / "toolsets.py").is_file():
            sys.path.insert(0, str(source))
            break
    from toolsets import TOOLSETS
    return TOOLSETS.keys()


def declarations(guides, packs, builtins):
    columns = {}
    for directory, filename in ((Path(guides), "guide.yaml"), (Path(packs), "pack.yaml")):
        for path in sorted(directory.glob(f"*/{filename}")):
            row = config.yaml_load(path.read_bytes())
            role = path.parent.name
            if filename == "guide.yaml":
                if set(row) != {"core_toolsets"}:
                    raise ValueError("invalid_declaration")
            else:
                role = row.get("id")
                if not isinstance(role, str) or not role:
                    raise ValueError("invalid_declaration")
            names = row.get("core_toolsets", [])
            if (role in columns or not isinstance(names, list)
                    or any(not isinstance(name, str) or name not in builtins for name in names)):
                raise ValueError("invalid_declaration")
            columns[role] = names
    return columns


def _tools(value):
    if not isinstance(value, list) or any(not isinstance(name, str) for name in value):
        raise ValueError("invalid_platform_toolsets")
    return value


def tool_search_mode(policy):
    """Read the owner's explicit override, leaving unconfigured homes alone."""
    value = policy
    for key in ("tools", "tool_search", "enabled"):
        if not isinstance(value, dict):
            raise ValueError("invalid_tool_search_policy")
        if key not in value:
            return None
        value = value[key]
    if value not in ("auto", "on", "off"):
        raise ValueError("invalid_tool_search_policy")
    return value


def _apply_tool_search(value, mode):
    if mode is None:
        return False
    tools = value.setdefault("tools", {})
    if not isinstance(tools, dict):
        raise ValueError("invalid_tool_search_config")
    search = tools.setdefault("tool_search", {})
    if not isinstance(search, dict):
        raise ValueError("invalid_tool_search_config")
    if search.get("enabled") == mode:
        return False
    search["enabled"] = mode
    return True


def assemble(before, *, access, columns, builtins, tool_search=None):
    """Return projected bytes and a drift summary without config values."""
    if not isinstance(access, (list, tuple)) or any(not isinstance(name, str) for name in access):
        raise ValueError("invalid_access")
    if any(name not in columns for name in access):
        raise ValueError("undeclared_access")
    needed = dict.fromkeys(tool for name in access for tool in columns[name])

    try:
        value = json.loads(before)
        json_format = True
    except ValueError:
        value = config.yaml_load(before, config.CONFIG)
        json_format = False
    if not isinstance(value, dict):
        raise ValueError("CONFIG_INVALID")
    platforms = value.setdefault("platform_toolsets", {})
    if not isinstance(platforms, dict):
        raise ValueError("invalid_platform_toolsets")
    missing_platforms = not {"slack", "hejo"} <= platforms.keys()
    slack = _tools(platforms.setdefault("slack", []))
    hejo = _tools(platforms.get("hejo", []))
    added = [name for name in needed if name not in slack]
    removed = [name for name in slack if name in builtins and name not in needed]

    # Mutate a round-trip sequence so comments stay with surviving Slack items.
    for index in range(len(slack) - 1, -1, -1):
        if slack[index] in removed:
            del slack[index]
    slack.extend(added)
    mirror = {"slack": slack}
    config.copy_slack_toolsets(mirror)
    new_hejo = mirror["hejo"]
    if "hejo" not in platforms or hejo != new_hejo:
        platforms["hejo"] = new_hejo
    search_changed = _apply_tool_search(value, tool_search)
    if not (missing_platforms or added or removed or hejo != new_hejo or search_changed):
        return before, None
    difference = {
        "access": list(access), "slack_add": added, "slack_remove": removed,
        "hejo_add": list((Counter(new_hejo) - Counter(hejo)).elements()),
        "hejo_remove": list((Counter(hejo) - Counter(new_hejo)).elements()),
        "hejo_order_changed": hejo != new_hejo and Counter(hejo) == Counter(new_hejo),
    }
    if search_changed:
        difference["tool_search_changed"] = True
    after = ((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
             if json_format else config.yaml_bytes(value, config.CONFIG))
    return after, difference
