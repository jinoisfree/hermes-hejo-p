"""The tools a conversation may use, calculated in one place.

The request filter (what the model is offered) and the execution check (what may actually run, also
through ``tool_call``) both ask :func:`resolve` for the same answer, so they cannot drift apart.
Tool Search keeps the plugin tools in a catalog and leaves the model three keys; the filter keeps
those keys, shows only the in-scope part of the catalog, and the execution check still refuses
anything out of scope.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Callable

from hermes_owner_chat import OWNER_CHAT_PLATFORMS

LOG = logging.getLogger("team_delegation.personal")

DOCTOR, READONLY, CARD, WIKI, EXECUTOR = "doctor", "readonly", "card", "wiki", "executor"

# The executor's own direct tools; roles, apps and learning add to it in ``_executor_allowed``.
EXECUTOR_TOOLS = frozenset({
    "calendar_direct_lookup", "google_calendar_color_get", "google_calendar_color_set",
    "apple_notes_direct_lookup", "gmail_direct", "messages_direct_lookup",
    "personal_work_bundle", "personal_work_rollback",
    "common_work_create", "common_work_get", "common_work_link", "common_work_complete",
    "knowledge_ref_link", "knowledge_ref_get", "knowledge_ref_unlink",
    "memory", "session_search",
})
CARD_EXCLUDED_TOOLS = frozenset({"computer_use", "skill_manage"})

# What the model is told about its tools; the one place that words the scope.
SCOPE_NOTICE = ("the tools shown here and, when tool_search is offered, the tools it finds in the same scope. "
                "If a Calendar, Notes, or Mail tool is not shown, find it with tool_search first and call it with tool_call.")

REFUSAL = "이 대화에서 쓸 수 없는 도구: {name}. tool_search로 찾을 수 있어도 이 대화의 도구 범위 밖이면 실행하지 않는다."


@dataclass(frozen=True)
class Scope:
    kind: str
    permits: Callable[[str], bool]
    hint: str = ""


@dataclass(frozen=True)
class Offer:
    """A filtered request with the names the model can reach: shown directly, or behind the keys."""
    request: dict[str, Any]
    visible: tuple[str, ...]
    warehouse: tuple[str, ...]


def keys() -> frozenset[str]:
    from tools.tool_search import BRIDGE_TOOL_NAMES
    return BRIDGE_TOOL_NAMES


def identity(services) -> tuple[str, str]:
    profile = (services.get_session_env("HERMES_SESSION_PROFILE", "") or os.environ.get("HERMES_PROFILE")
               or services._home_profile() or "").strip()
    platform = (services.get_session_env("HERMES_SESSION_PLATFORM", "") or "").strip().lower()
    return profile, platform


def _readonly_allowed(services) -> set[str]:
    from hermes_constants import get_hermes_home
    from hermes_execution.google_workspace import TOOLS
    from hermes_facility.app_registry import offered
    roles, scopes, host = services.personal_roles, services.personal_scopes, services.host
    if scopes is not None and scopes.config(host) is not None:
        allowed = (roles.READS | scopes.SCOPED_TOOLS | roles.SECRETARY_FILES | roles.SECRETARY_BROWSER) - {"notion"}
    else:
        allowed = set(roles.READS)
    return allowed | set(TOOLS) | services.selected_skills.offered(host) | services.media_save.offered(host) \
        | offered(get_hermes_home())


def _executor_allowed(services, profile: str) -> set[str]:
    roles, scopes, host = services.personal_roles, services.personal_scopes, services.host
    allowed = set(EXECUTOR_TOOLS) | services.LEARNING_TOOLS
    allowed |= services.selected_skills.offered(host) | services.media_save.offered(host)
    if services.team.has_access(profile, "work"):
        allowed |= roles.WORK_TOOLS
        allowed |= scopes.SCOPED_TOOLS if scopes.config(host) is not None else frozenset()
        allowed.discard("messages_direct_lookup")
    if services.team.has_access(profile, "personal"):
        allowed |= services.LEAD_CHAT_TOOLS
    if services._team_kit_review_skill_write("skill_manage"):
        allowed.add("skill_manage")
    return allowed


def resolve(services, **context: Any) -> Scope | None:
    """The scope of the current conversation, or None when its tools are not restricted."""
    profile, platform = identity(services)
    team = services.team
    if team.has_access(profile, "doctor") or team.has_access(
            str(getattr(services._PLUGIN_CONTEXT, "profile_name", "") or ""), "doctor"):
        from . import paseo_authority
        decided: list[bool] = []  # the owner-request check reads the session; ask it once per scope

        def paseo_ok() -> bool:
            if not decided:
                try:
                    paseo_authority.require(**context)
                    decided.append(True)
                except Exception:
                    decided.append(False)
            return decided[0]
        return Scope(DOCTOR, lambda name: name != "paseo" or paseo_ok())
    if services.personal_roles.enabled(services.host) and team.has_access(profile, "personal"):
        allowed = _readonly_allowed(services)
        return Scope(READONLY, allowed.__contains__)
    if team.has_access(profile, "personal") and services._lead_browse_context() == "kanban":
        page_tools = services.WEB_READ_TOOLS | services.LEAD_BROWSE_TOOLS
        return Scope(CARD, lambda name: name not in CARD_EXCLUDED_TOOLS
                     and (not name.startswith("browser_") or name in page_tools))
    chat = platform in OWNER_CHAT_PLATFORMS
    if services._is_wiki(profile) and chat:
        from hermes_facility.owner_text import render
        return Scope(WIKI, lambda name: not services._reads_the_web(name),
                     hint=render("<<default_name>> does not search or browse the web in chat; "
                                 "<<personal_full_name>> does web research"))
    if services._is_executor(profile) and chat:
        allowed = _executor_allowed(services, profile)
        return Scope(EXECUTOR, allowed.__contains__,
                     hint=f"{services.PERSONAL_PROFILE} routed personal work permits only Calendar, "
                          "Apple Notes, Gmail, and Messages direct tools"
                          + (", plus web search, page reading, files in its readable folders, and its own background cards"
                             if team.has_access(profile, "personal") else ""))
    return None


def execution_problem(services, tool_name: str, **context: Any) -> str | None:
    """Why this call must not run in this conversation, or None. A scope that cannot be calculated refuses."""
    try:
        scope = resolve(services, **context)
        if scope is None or tool_name in keys() or scope.permits(tool_name):
            return None
        return REFUSAL.format(name=tool_name) + (f" {scope.hint}" if scope.hint else "")
    except Exception as exc:
        LOG.warning("tool scope could not be calculated for a call; refused (%s)", type(exc).__name__)
        return REFUSAL.format(name=tool_name) + " 도구 범위를 계산하지 못해 막았다."


def request_format(schema: dict[str, Any], like: list[dict[str, Any]]) -> dict[str, Any]:
    """Chat-completions requests carry ``{type, function}``; Codex Responses carries flat ``{type, name, ...}``."""
    if not like or any("function" in tool for tool in like):
        return schema
    function = schema["function"]
    return {"type": "function", "name": function["name"], "description": function.get("description", ""),
            "strict": False, "parameters": function.get("parameters", {"type": "object", "properties": {}})}


def _catalog(services, context: dict[str, Any]) -> list[dict[str, Any]]:
    """Every tool the session's toolsets register, before Tool Search collapses the plugin tools."""
    import model_tools
    from agent.skill_utils import parse_config_string_list
    from hermes_cli.config import load_config_readonly
    from hermes_cli.tools_config import _get_platform_tools
    config = load_config_readonly()
    platform = str(context.get("platform") or services.get_session_env("HERMES_SESSION_PLATFORM", "")).strip().lower()
    return model_tools.get_tool_definitions(
        enabled_toolsets=sorted(_get_platform_tools(config, platform)),
        disabled_toolsets=parse_config_string_list((config.get("agent") or {}).get("disabled_toolsets")) or None,
        quiet_mode=True, skip_tool_search_assembly=True)


def warehouse(services, scope: Scope, context: dict[str, Any]) -> tuple[list[dict[str, Any]] | None, list[str]]:
    """(the in-scope catalog, its tool names); the catalog is None when the scope hides nothing from it,
    so the keys already shown stay as they are."""
    from tools import tool_search as ts
    name_of = services._tool_schema_name
    catalog = _catalog(services, context)
    defer = ts.load_config().effective_defer_tools
    stored = ts.classify_tools(catalog, defer)[1]
    inside = [tool for tool in catalog if scope.permits(name_of(tool))]
    names = [name_of(tool) for tool in ts.classify_tools(inside, defer)[1]]
    return (None if len(names) == len(stored) else inside), names


def rebuild_listing(services, inside: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The three key schemas for the in-scope catalog, with the core's own listing format."""
    import model_tools
    from tools import tool_search as ts
    assembled = ts.assemble_tool_defs(inside, context_length=model_tools._resolve_active_context_length(),
                                      config=ts.load_config())
    return [tool for tool in assembled.tool_defs if services._tool_schema_name(tool) in keys()] or ts.bridge_tool_schemas(0)


def restrict(services, request: dict[str, Any], scope: Scope, **context: Any) -> Offer:
    """Keep the in-scope tools and the three keys; show only the in-scope catalog behind the keys."""
    tools = request.get("tools")
    if not isinstance(tools, list):
        return Offer(request, (), ())
    name_of, bridge = services._tool_schema_name, keys()
    kept = [tool for tool in tools if name_of(tool) in bridge or scope.permits(name_of(tool))]
    visible = tuple(sorted(name for name in map(name_of, kept) if name not in bridge))
    behind: tuple[str, ...] = ()
    if any(name_of(tool) in bridge for tool in kept):
        from tools import tool_search as ts
        schemas = None
        try:
            inside, names = warehouse(services, scope, context)
            behind = tuple(sorted(names))
            if inside is not None:
                schemas = rebuild_listing(services, inside)
        except Exception as exc:
            LOG.warning("tool scope could not rebuild the tool_search listing; keys kept without it (%s)",
                        type(exc).__name__)
            schemas = ts.bridge_tool_schemas(len(behind))
        if schemas is not None:
            kept = [tool for tool in kept if name_of(tool) not in bridge] + [
                request_format(schema, tools) for schema in schemas]
    return Offer({**request, "tools": kept}, visible, behind)
