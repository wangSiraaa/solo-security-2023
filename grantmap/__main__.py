"""Report ribbon readings and warranty-room delivery decisions.

The roster is read exactly as :mod:`grantmap.inventory` and
:mod:`grantmap.resolve` do for the other commands; ribbons and the scenario
itself come from the same self-made JSON snapshot.
"""

import argparse
import json
from pathlib import Path

from .inventory import load
from .resolve import effective
from .ribbon import Strip, categories_on, load_ribbons, pass_categories
from .warranty import (
    ARRANGEMENT_CONTINUOUS,
    ARRANGEMENT_SEGMENTED,
    Box,
    Case,
    KIND_COLORANT,
    WarrantyRoom,
    eligible_recipients,
    readable_categories,
)


def _load_scenario(path: Path, roster: Path | None = None):
    inventory = load(roster or path)
    ribbons = load_ribbons(path)
    raw = json.loads(path.read_text(encoding='utf-8'))
    scenario = raw.get('warranty')
    if scenario is None:
        raise ValueError(f'{path} has no warranty scenario')
    room = WarrantyRoom(ribbons, scenario.get('approved_external', []))
    for item in scenario.get('cases', []):
        room.add_case(Case(
            number=item['number'],
            kind=item.get('kind', KIND_COLORANT),
            small_segment_allowed=item.get('small_segment_allowed', False),
            manufacturer_approval=item.get('manufacturer_approval', False),
            require_head=item.get('require_head', False),
            valid_from=item.get('valid_from'),
            valid_until=item.get('valid_until'),
        ))
    for item in scenario.get('boxes', []):
        box = Box(
            id=item['id'],
            ribbon=item['ribbon'],
            strips=tuple(
                Strip(
                    id=value['id'],
                    ribbon=item['ribbon'],
                    start=value['start'],
                    end=value['end'],
                    holes=tuple(value.get('holes', [])),
                )
                for value in item['strips']
            ),
            sealed=item.get('sealed', False),
        )
        room.register_box(box)
    for item in scenario.get('received', []):
        room.receive(item['case'], item['box'])
    for item in scenario.get('permits', []):
        room.permit(item['case'], item.get('strip'))
    return inventory, ribbons, scenario, room


def _describe(inventory, ribbons, options) -> dict:
    ribbon = ribbons[options.ribbon]
    result = {
        'ribbon': ribbon.id,
        'cells': len(ribbon.cells),
        'holes': sorted(cell.index for cell in ribbon.cells if cell.hole),
        'readable_by': {
            name: sorted(readable_categories(inventory, name))
            for name in sorted(inventory.services)
        },
    }
    if options.start is not None or options.end is not None:
        start = 0 if options.start is None else options.start
        end = len(ribbon.cells) - 1 if options.end is None else options.end
        result['segment'] = {
            'start': start,
            'end': end,
            'categories_actually_carried': sorted(categories_on(ribbon, start, end)),
            'categories_one_forward_pass_shows': sorted(pass_categories(ribbon, start, end)),
        }
    return result


def _deliver(inventory, room, options) -> dict:
    delivery = room.deliver(
        options.case, options.strip, options.recipient,
        inventory, options.arrangement, getattr(options, 'day', None),
    )
    return {
        'case': delivery.case,
        'box': delivery.box,
        'strip': delivery.sample.id,
        'start': delivery.sample.start,
        'end': delivery.sample.end,
        'categories': list(delivery.categories),
        'recipient': delivery.recipient,
        'roster': delivery.roster,
        'arrangement': delivery.arrangement,
        'continuity_witnessed': delivery.continuity_witnessed,
        'sealed_after': room.box(delivery.box).sealed,
    }


def _run_steps(inventory, room, steps) -> list[dict]:
    """Execute a self-made step sequence in one session.

    A step either asserts a decision or records the expected refusal of a
    request; ``expect_error`` strings are matched as substrings.
    """

    log = []
    for position, step in enumerate(steps):
        action = step['action']
        try:
            if action == 'read-back':
                result = room.read_back(step['case'])
            elif action == 'available':
                result = room.available(
                    step['case'], step['recipient'], inventory, step.get('day'))
            elif action == 'deliver':
                result = _deliver(inventory, room, argparse.Namespace(
                    case=step['case'], strip=step['strip'],
                    recipient=step['recipient'], arrangement=step['arrangement'],
                    day=step.get('day')))
            elif action == 'cut':
                left, right = room.cut(step['case'], step['boundary'],
                                       step.get('strip'))
                result = {'left': left.id, 'right': right.id}
            elif action == 'seal':
                room.seal(step['box'])
                result = {'sealed': room.box(step['box']).sealed}
            elif action == 'return':
                room.return_roll(step['box'])
                result = {'sealed': room.box(step['box']).sealed}
            elif action == 'permit':
                permitted = room.permit(step['case'], step.get('strip'))
                result = {'permitted': permitted.id}
            elif action == 'fetch':
                delivery = room.fetch(step['case'])
                result = {
                    'case': delivery.case,
                    'strip': delivery.sample.id,
                    'start': delivery.sample.start,
                    'end': delivery.sample.end,
                    'fetched': delivery.fetched,
                }
            else:
                raise ValueError(f'unknown step action: {action}')
        except (KeyError, ValueError) as error:
            message = str(error)
            expected = step.get('expect_error')
            if expected is None or expected not in message:
                raise
            log.append({'step': position, 'action': action,
                        'refused': message})
            continue
        if step.get('expect_error') is not None:
            raise ValueError(
                f'step {position} ({action}) was expected to fail, but returned {result}')
        log.append({'step': position, 'action': action, 'result': result})
    return log


def _warranty(inventory, ribbons, scenario, room, options) -> dict:
    action = options.warranty_action
    if action == 'run':
        return {'steps': _run_steps(inventory, room, scenario.get('steps', []))}
    if action == 'recipients':
        return {
            'categories': sorted(set(options.category)),
            'eligible': list(eligible_recipients(
                inventory, options.category, scenario.get('approved_external')),
            ),
        }
    if action == 'read-back':
        return room.read_back(options.case)
    if action == 'available':
        return room.available(options.case, options.recipient, inventory, options.day)
    if action == 'deliver':
        return _deliver(inventory, room, options)
    if action == 'fetch':
        delivery = room.fetch(options.case)
        return {
            'case': delivery.case,
            'strip': delivery.sample.id,
            'start': delivery.sample.start,
            'end': delivery.sample.end,
            'fetched': delivery.fetched,
        }
    raise ValueError(f'unknown warranty action: {action}')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('--roster', type=Path,
                        help='read scope snapshot effective for this request')
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('services')
    inspect = sub.add_parser('effective')
    inspect.add_argument('service')

    describe = sub.add_parser('describe')
    describe.add_argument('ribbon')
    describe.add_argument('--start', type=int)
    describe.add_argument('--end', type=int)

    warranty = sub.add_parser('warranty')
    war = warranty.add_subparsers(dest='warranty_action', required=True)
    war.add_parser('run')
    recipients = war.add_parser('recipients')
    recipients.add_argument('--category', action='append', default=[])
    read_back = war.add_parser('read-back')
    read_back.add_argument('case')
    available = war.add_parser('available')
    available.add_argument('case')
    available.add_argument('recipient')
    available.add_argument('--day', type=int)
    deliver = war.add_parser('deliver')
    deliver.add_argument('case')
    deliver.add_argument('strip')
    deliver.add_argument('recipient')
    deliver.add_argument('--arrangement', required=True,
                         choices=[ARRANGEMENT_CONTINUOUS, ARRANGEMENT_SEGMENTED])
    deliver.add_argument('--day', type=int)
    fetch = war.add_parser('fetch')
    fetch.add_argument('case')

    options = parser.parse_args()
    try:
        inventory = load(options.roster or options.inventory)
        if options.action == 'services':
            result = [
                {'name': service.name, 'owner': service.owner, 'roles': list(service.roles)}
                for service in sorted(inventory.services.values(), key=lambda item: item.name)
            ]
        elif options.action == 'effective':
            permissions = effective(inventory, options.service)
            result = [
                {'scope': perm.scope, 'operation': perm.operation,
                 'defining_roles': permissions[perm]}
                for perm in sorted(permissions, key=lambda p: (p.scope, p.operation))
            ]
        elif options.action == 'describe':
            result = _describe(inventory, load_ribbons(options.inventory), options)
        elif options.action == 'warranty':
            _, ribbon_map, scenario, room = _load_scenario(
                options.inventory, options.roster)
            result = _warranty(inventory, ribbon_map, scenario, room, options)
        else:  # pragma: no cover - argparse guarantees one of the above
            raise ValueError(f'unknown action: {options.action}')
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f'{error}\n')
    print(json.dumps({'revision': inventory.revision, 'result': result}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
