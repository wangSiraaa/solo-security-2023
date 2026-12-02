"""Load the offline inventory. Names are opaque within their stated type."""

from dataclasses import dataclass
from pathlib import Path
import json


@dataclass(frozen=True)
class Service:
    name: str
    owner: str
    roles: tuple[str, ...]


@dataclass(frozen=True)
class Permission:
    scope: str
    operation: str


@dataclass(frozen=True)
class Role:
    name: str
    includes: tuple[str, ...]
    permissions: tuple[Permission, ...]


@dataclass(frozen=True)
class Inventory:
    revision: str
    services: dict[str, Service]
    roles: dict[str, Role]


def _strings(values):
    if not all(isinstance(value, str) and value for value in values):
        raise ValueError('expected a nonempty string for each name')
    return tuple(values)


def load(path: Path) -> Inventory:
    raw = json.loads(path.read_text(encoding='utf-8'))
    services: dict[str, Service] = {}
    roles: dict[str, Role] = {}
    for item in raw['services']:
        name, owner = _strings((item['name'], item['owner']))
        if name in services:
            raise ValueError(f'duplicate service: {name}')
        services[name] = Service(name, owner, _strings(item.get('roles', [])))
    for item in raw['roles']:
        name, = _strings((item['name'],))
        if name in roles:
            raise ValueError(f'duplicate role: {name}')
        permissions = tuple(
            Permission(*_strings((value['scope'], value['operation'])))
            for value in item.get('permissions', [])
        )
        roles[name] = Role(name, _strings(item.get('includes', [])), permissions)
    references = {role for service in services.values() for role in service.roles}
    references.update(role for record in roles.values() for role in record.includes)
    if missing := references - roles.keys():
        raise ValueError(f'unknown roles: {", ".join(sorted(missing))}')
    revision, = _strings((raw['revision'],))
    return Inventory(revision, services, roles)
