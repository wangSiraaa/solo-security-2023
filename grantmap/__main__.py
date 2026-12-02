"""Inspect a synthetic service-permission inventory."""

import argparse
import json
from pathlib import Path

from .inventory import load
from .resolve import effective


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory', type=Path)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('services')
    inspect = sub.add_parser('effective')
    inspect.add_argument('service')
    options = parser.parse_args()
    try:
        inventory = load(options.inventory)
        if options.action == 'services':
            result = [
                {'name': service.name, 'owner': service.owner, 'roles': list(service.roles)}
                for service in sorted(inventory.services.values(), key=lambda item: item.name)
            ]
        else:
            permissions = effective(inventory, options.service)
            result = [
                {'scope': perm.scope, 'operation': perm.operation, 'defining_roles': permissions[perm]}
                for perm in sorted(permissions, key=lambda p: (p.scope, p.operation))
            ]
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f'{error}\n')
    print(json.dumps({'revision': inventory.revision, 'result': result}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
