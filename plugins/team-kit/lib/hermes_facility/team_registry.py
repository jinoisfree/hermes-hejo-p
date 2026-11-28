"""Read employee access and the owner’s routing choice from their respective sources."""
from __future__ import annotations

from copy import deepcopy
import logging
import os
from pathlib import Path

from hermes_facility import read_cache

logger = logging.getLogger(__name__)

ACCESS = ("personal", "work", "doctor", "wiki", "customers", "sns", "standby", "responder")
_WARNED: set[tuple] = set()


def root_home() -> Path:
    """루트 홈. 프로필 홈(<루트>/profiles/<id>)에서 불러도 같은 루트를 돌려준다."""
    try:
        from hermes_constants import get_hermes_home
        home = Path(get_hermes_home())
    except Exception:
        home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
    return home.parent.parent if home.parent.name == "profiles" else home


def team_file() -> Path:
    configured = os.environ.get("HERMES_TEAM_FILE")
    return Path(configured) if configured else root_home() / "owner" / "team.yaml"


def _warn(path: Path, reason: str) -> None:
    key = (str(path), reason)
    if key not in _WARNED:
        _WARNED.add(key)
        logger.warning("team registry %s: %s", path, reason)


def _parse(text: str):
    try:
        import hermes_yaml
        return hermes_yaml.safe_load(text)
    except ImportError:
        from ruamel.yaml import YAML
        return YAML(typ="safe").load(text)


def _stamp(path):
    stat = path.stat()
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


def _optional_stamp(path):
    try:
        return _stamp(path)
    except OSError:
        return None


def _read_document(path: Path) -> dict:
    def parse(text):
        document = _parse(text)
        if not isinstance(document, dict) or not isinstance(document.get("agents"), dict):
            raise ValueError("TEAM_INVALID")
        return document

    return read_cache.remembered(
        ("team", str(path)), _stamp(path), lambda: parse(path.read_text(encoding="utf-8")), share=True
    )


def read_team(root) -> dict:
    """Return the validated roster document for an explicit home, including app grants."""
    try:
        return deepcopy(_read_document(Path(root) / "owner/team.yaml"))
    except FileNotFoundError:
        return {"version": 1, "agents": {}}


def _first_available(ids):
    return "default" if "default" in ids else (ids[0] if ids else None)


def default_responder(agents, members=None):
    """Resolve the responder from a normalized roster, then fall back in roster order."""
    ids = [profile for profile in agents if members is None or profile in members]
    return next(
        (profile for profile in ids if "responder" in (agents[profile].get("roles") or ())),
        _first_available(ids),
    )


def _routing_target(policy_path, ids):
    try:
        policy = read_cache.remembered(
            ("team-routing", str(policy_path)), _stamp(policy_path),
            lambda: _parse(policy_path.read_text(encoding="utf-8")), share=True,
        )
    except FileNotFoundError:
        policy = None
    except Exception as exc:
        _warn(policy_path, f"unreadable routing policy ({type(exc).__name__})")
        policy = None
    routing = policy.get("routing") if isinstance(policy, dict) else None
    configured = routing.get("default_responder") if isinstance(routing, dict) else None
    return configured if isinstance(configured, str) and configured in ids else _first_available(ids)


def _strings(value):
    return tuple(str(v).strip() for v in value if str(v).strip()) if isinstance(value, (list, tuple)) else ()


def _read(path: Path, policy_path: Path) -> dict[str, dict]:
    try:
        agents = _read_document(path)["agents"]
    except FileNotFoundError:
        _warn(path, "file not found")
        return {}
    except Exception as exc:
        _warn(path, f"unreadable ({type(exc).__name__})")
        return {}
    entries = {str(key).strip(): value for key, value in agents.items() if str(key).strip()}
    if not entries:
        _warn(path, "no agents listed")
        return {}
    target = _routing_target(policy_path, list(entries))
    roster = {}
    for profile, value in entries.items():
        value = value if isinstance(value, dict) else {}
        if "roles" in value:
            _warn(path, "legacy roles key present; access disabled for affected roster entries")
            roles = ()
        else:
            roles = tuple(role for role in _strings(value.get("access")) if role != "responder")
            if profile == target:
                roles += ("responder",)
        name = str(value.get("name") or "").strip() or profile
        roster[profile] = {"name": name, "label": str(value.get("label") or "").strip() or name,
                           "roles": roles, "aliases": _strings(value.get("aliases"))}
    return roster


def _roster(path, policy_path):
    return read_cache.remembered(
        ("team-roster", str(path), str(policy_path)),
        (_optional_stamp(path), _optional_stamp(policy_path)),
        lambda: _read(path, policy_path), share=True,
    )


def roster_at(root) -> dict[str, dict]:
    """Return the normalized roster for an explicit home, independent of process overrides."""
    owner = Path(root) / "owner"
    return _roster(owner / "team.yaml", owner / "policy.yaml")


def roster() -> dict[str, dict]:
    """Return the normalized roster for this process."""
    path = team_file()
    owner = path.parent if path.parent.name == "owner" else root_home() / "owner"
    policy = os.environ.get("HERMES_OWNER_POLICY_FILE")
    return _roster(path, Path(policy) if policy else owner / "policy.yaml")


def profiles() -> tuple[str, ...]:
    """직원 id 전체(명부 순서)."""
    return tuple(roster())


def profiles_sorted() -> tuple[str, ...]:
    """직원 id 전체: default(루트)가 맨 앞, 나머지는 이름순(점검·보고서 목록용)."""
    return tuple(sorted(roster(), key=lambda p: (p != "default", p)))


def agents_with(role: str) -> tuple[str, ...]:
    return tuple(p for p, v in roster().items() if role in v["roles"])


def first_with(role: str):
    found = agents_with(role)
    return found[0] if found else None


def has_access(profile, *roles: str) -> bool:
    """profile이 roles 중 하나라도 가지면 참. 명부에 없는 id는 항상 거짓."""
    entry = roster().get(str(profile or "").strip())
    return bool(entry) and any(role in entry["roles"] for role in roles)


def access_of(profile) -> tuple[str, ...]:
    entry = roster().get(str(profile or "").strip())
    return entry["roles"] if entry else ()


def name_of(profile) -> str:
    """사람에게 보이는 표시 이름. 명부에 없으면 id 그대로."""
    entry = roster().get(str(profile or "").strip())
    return entry["name"] if entry else str(profile or "")


def label_of(profile) -> str:
    """보고서·목록에 쓰는 이름(label이 없으면 name)."""
    entry = roster().get(str(profile or "").strip())
    return entry["label"] if entry else str(profile or "")


def pick(table: dict, profile, *default):
    """직책 이름을 키로 가진 표에서 profile이 가진 첫 직책의 값. 없으면 default(주면) 아니면 KeyError."""
    for role, value in table.items():
        if has_access(profile, role):
            return value
    if default:
        return default[0]
    raise KeyError(profile)


def mentioned(text: str) -> list[str]:
    """글 속에 별칭(aliases)이 들어 있는 직원 id들(명부 순서)."""
    text = str(text or "")
    return [p for p, v in roster().items() if any(a in text for a in v["aliases"])]


def home_of(profile: str, root=None) -> Path:
    """default는 루트 홈, 나머지는 <루트>/profiles/<id>."""
    base = Path(root) if root is not None else root_home()
    return base if profile == "default" else base / "profiles" / profile


def home_of_access(role: str, root=None) -> Path:
    """직책 담당자의 홈. 담당자가 없으면 존재하지 않는 자리 표시 경로(읽기·쓰기가 모두 실패하도록)."""
    profile = first_with(role)
    if profile is None:
        base = Path(root) if root is not None else root_home()
        return base / "profiles" / f"(no-{role}-agent)"
    return home_of(profile, root)


def profile_of_home(home) -> str | None:
    """홈 경로의 직원 id. 폴더 이름이 명부의 id이면 그것, 루트 홈이면 default, 아니면 None."""
    if not home:
        return None
    path = Path(home)
    agents = roster()
    if path.name != "default" and path.name in agents:
        return path.name
    if "default" in agents:
        try:
            if path.resolve() == root_home().resolve():
                return "default"
        except OSError:
            pass
    return None


def home_has_access(home, *roles: str) -> bool:
    return has_access(profile_of_home(home), *roles)
