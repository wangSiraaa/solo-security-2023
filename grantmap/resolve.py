"""Resolve the current membership graph for one service."""

from .inventory import Inventory, Permission


def effective(inventory: Inventory, service_name: str) -> dict[Permission, tuple[str, ...]]:
    service = inventory.services[service_name]
    seen: set[str] = set()
    active: set[str] = set()
    sources: dict[Permission, set[str]] = {}

    def visit(name: str) -> None:
        if name in active:
            raise ValueError(f'role recursion includes {name}')
        if name in seen:
            return
        role = inventory.roles[name]
        active.add(name)
        for permission in role.permissions:
            sources.setdefault(permission, set()).add(name)
        for included in role.includes:
            visit(included)
        active.remove(name)
        seen.add(name)

    for name in service.roles:
        visit(name)
    return {permission: tuple(sorted(names)) for permission, names in sources.items()}
