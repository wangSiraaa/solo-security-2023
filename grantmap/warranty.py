"""Warranty-room intake, sample custody, and delivery decisions.

The room receives boxes, reads back the permitted sample from the box it
actually received, and hands the genuine inspection piece to the customer who
presents the case number.  Delivery eligibility is the read scope each service
has in the roster *effective at delivery*, never a later revision.

Two guarantees are modelled:

``continuous``
    The whole roll goes to an in-house room with full-roll read scope, which may
    promise a continuous walking-band check.  Taking the whole roll seals it;
    afterwards an external station's urgent single-segment check must wait for
    the roll to be returned.

``segmented``
    While cells can still be tracked, a sample is cut and sent to an approved
    external station, which may issue a colourant order that shift.

Physical facts always win over paperwork:

* two witness holes attest continuity only if both sit on one uncut piece of
  the original ribbon; photographs of two cut ends are never spliced,
* an earlier imprint survives a later press on the same cell, so a strip is
  judged by its full imprint history, not by one end-of-shift pass,
* a manufacturer's approval is recorded but never authorises a shipment, and
  changing a case's small-segment qualification does not replace physical or
  roster eligibility.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable, Mapping

from .inventory import Inventory
from .resolve import effective
from .ribbon import (
    Ribbon,
    Strip,
    attest_continuous,
    categories_on,
    cut_strip,
)

KIND_CONTINUITY = 'continuity'  # walking-band fault: two holes on one continuous ribbon
KIND_COLORANT = 'colorant'      # a small segment suffices for a colourant check

ARRANGEMENT_CONTINUOUS = 'continuous'
ARRANGEMENT_SEGMENTED = 'segmented'


@dataclass(frozen=True)
class Case:
    number: str
    kind: str
    small_segment_allowed: bool = False
    manufacturer_approval: bool = False  # audit only; never an authorisation
    require_head: bool = False           # customer must inspect the print head
    valid_from: int | None = None
    valid_until: int | None = None


@dataclass(frozen=True)
class Box:
    id: str
    ribbon: str
    strips: tuple[Strip, ...]
    sealed: bool = False


@dataclass(frozen=True)
class Cut:
    box: str
    strip: str
    boundary: int


@dataclass(frozen=True)
class Season:
    arrangement: str
    customers: tuple[str, ...]
    day: int | None = None


@dataclass(frozen=True)
class Delivery:
    case: str
    box: str
    sample: Strip
    categories: tuple[str, ...]
    recipient: str
    roster: str
    arrangement: str
    continuity_witnessed: bool
    day: int | None
    fetched: bool = False


# --------------------------------------------------------------------------
# Roster reading
# --------------------------------------------------------------------------

def readable_categories(inventory: Inventory, service: str) -> frozenset[str]:
    """Scopes ``service`` may read under this roster snapshot."""

    if service not in inventory.services:
        raise KeyError(f'unknown service: {service}')
    permissions = effective(inventory, service)
    return frozenset(p.scope for p in permissions if p.operation == 'read')


def eligible_recipients(inventory: Inventory, categories: Iterable[str],
                        approved: Iterable[str] | None = None) -> tuple[str, ...]:
    """Services that may read every category a sample actually carries."""

    wanted = set(categories)
    names = sorted(inventory.services)
    if approved is not None:
        allowed = set(approved)
        names = [name for name in names if name in allowed]
    return tuple(name for name in names if wanted <= readable_categories(inventory, name))


def sell_arrangement(arrangement: str, customers: Iterable[str],
                     day: int | None = None) -> Season:
    """The counter sells this season's one arrangement to two customers."""

    if arrangement not in (ARRANGEMENT_CONTINUOUS, ARRANGEMENT_SEGMENTED):
        raise ValueError(f'unknown arrangement: {arrangement}')
    names = tuple(customers)
    if len(names) != 2:
        raise ValueError('one warranty arrangement is sold to exactly two customers')
    if names[0] == names[1]:
        raise ValueError('the two customers must be distinct')
    return Season(arrangement, names, day)


# --------------------------------------------------------------------------
# Warranty room
# --------------------------------------------------------------------------

class WarrantyRoom:
    def __init__(self, ribbons: Mapping[str, Ribbon],
                 approved_external: Iterable[str] = ()) -> None:
        self._ribbons = dict(ribbons)
        self._boxes: dict[str, Box] = {}
        self._cases: dict[str, Case] = {}
        self._box_for_case: dict[str, str] = {}
        self._permitted: dict[str, tuple[str, str]] = {}   # case -> (box, strip)
        self._reserved: dict[tuple[str, str], str] = {}    # (box, strip) -> case
        self._cuts: list[Cut] = []
        self._out: dict[str, Strip] = {}                   # box -> whole roll out
        self._deliveries: dict[str, Delivery] = {}
        self._approved_external = frozenset(approved_external)

    # -- inventory ---------------------------------------------------------
    @property
    def ribbons(self) -> dict[str, Ribbon]:
        return self._ribbons

    @property
    def cuts(self) -> tuple[Cut, ...]:
        return tuple(self._cuts)

    def deliveries(self) -> tuple[Delivery, ...]:
        return tuple(self._deliveries.values())

    def box(self, box_id: str) -> Box:
        return self._require_box(box_id)

    def register_box(self, box: Box) -> None:
        if box.id in self._boxes:
            raise ValueError(f'duplicate box: {box.id}')
        ribbon = self._ribbons.get(box.ribbon)
        if ribbon is None:
            raise ValueError(f'box {box.id!r} references unknown ribbon {box.ribbon!r}')
        for strip in box.strips:
            if strip.ribbon != box.ribbon:
                raise ValueError(f'strip {strip.id!r} is not on ribbon {box.ribbon!r}')
            if not 0 <= strip.start <= strip.end < len(ribbon.cells):
                raise ValueError(f'strip {strip.id!r} range is outside ribbon {ribbon.id!r}')
            for index in strip.holes:
                if not strip.covers(index):
                    raise ValueError(f'strip {strip.id!r} claims a hole it does not hold')
                if not ribbon.cells[index].hole:
                    raise ValueError(f'strip {strip.id!r} claims a non-witness hole')
        self._boxes[box.id] = box

    def add_case(self, case: Case) -> None:
        if case.number in self._cases:
            raise ValueError(f'duplicate case: {case.number}')
        if case.kind not in (KIND_CONTINUITY, KIND_COLORANT):
            raise ValueError(f'unknown case kind: {case.kind}')
        self._cases[case.number] = case

    def set_small_segment(self, case_no: str, allowed: bool) -> None:
        """Change a case's small-segment qualification (audited, not enough
        on its own to authorise or forbid delivery)."""

        case = self._require_case(case_no)
        self._cases[case_no] = replace(case, small_segment_allowed=allowed)

    def receive(self, case_no: str, box_id: str) -> None:
        """The repair room registers that it received ``box_id`` for the case."""

        self._require_case(case_no)
        if box_id not in self._boxes:
            raise ValueError(f'box was not received: {box_id}')
        if case_no in self._box_for_case and self._box_for_case[case_no] != box_id:
            raise ValueError(f'case {case_no!r} is already bound to another box')
        self._box_for_case[case_no] = box_id

    # -- helpers -----------------------------------------------------------
    def _require_case(self, case_no: str) -> Case:
        try:
            return self._cases[case_no]
        except KeyError:
            raise KeyError(f'unknown case: {case_no}') from None

    def _require_box(self, box_id: str) -> Box:
        try:
            return self._boxes[box_id]
        except KeyError:
            raise KeyError(f'unknown box: {box_id}') from None

    def _require_box_for_case(self, case_no: str) -> Box:
        box_id = self._box_for_case.get(case_no)
        if box_id is None:
            raise ValueError(f'case {case_no!r} has no received box registered')
        return self._boxes[box_id]

    def _find_strip(self, box: Box, strip_id: str) -> Strip:
        for strip in box.strips:
            if strip.id == strip_id:
                return strip
        raise ValueError(f'strip {strip_id!r} is not in the received box {box.id!r}')

    def _replace_box(self, box_id: str, **changes) -> Box:
        updated = replace(self._boxes[box_id], **changes)
        self._boxes[box_id] = updated
        return updated

    @staticmethod
    def _is_full_roll(strip: Strip, ribbon: Ribbon) -> bool:
        return strip.start == 0 and strip.end == len(ribbon.cells) - 1

    @staticmethod
    def _has_imprint(ribbon: Ribbon, strip: Strip) -> bool:
        return any(strip.covers(imprint.cell) for imprint in ribbon.imprints)

    def _reservation(self, box: Box, strip: Strip) -> str | None:
        return self._reserved.get((box.id, strip.id))

    def _infer_arrangement(self, recipient: str) -> str:
        return (ARRANGEMENT_SEGMENTED if recipient in self._approved_external
                else ARRANGEMENT_CONTINUOUS)

    @staticmethod
    def _time_issue(case: Case, day: int | None) -> str | None:
        if case.valid_from is None and case.valid_until is None:
            return None
        if day is None:
            return f'case {case.number!r} has a validity window; a day is required'
        if case.valid_from is not None and day < case.valid_from:
            return f'case {case.number!r} is not valid before {case.valid_from}'
        if case.valid_until is not None and day > case.valid_until:
            return f'case {case.number!r} is not valid after {case.valid_until}'
        return None

    def _piece_issues(self, case: Case, recipient: str, inventory: Inventory,
                      box: Box, strip: Strip, arrangement: str, sealed: bool,
                      day: int | None) -> list[str]:
        """Everything that stops this one piece from being delivered as-is."""

        issues: list[str] = []
        ribbon = self._ribbons[strip.ribbon]
        categories = categories_on(ribbon, strip.start, strip.end)
        full_roll = self._is_full_roll(strip, ribbon)
        continuity = (case.kind == KIND_CONTINUITY
                      and attest_continuous(self._ribbons, [strip]))

        try:
            readable = readable_categories(inventory, recipient)
        except KeyError:
            return [f'unknown recipient {recipient!r}']
        missing = set(categories) - readable
        if missing:
            issues.append(
                f'{recipient!r} cannot read {", ".join(sorted(missing))} '
                f'under roster {inventory.revision!r}'
            )

        owner = self._reservation(box, strip)
        if owner is not None and owner != case.number:
            issues.append(f'strip is permitted to case {owner!r}')

        if sealed and arrangement == ARRANGEMENT_SEGMENTED:
            issues.append('roll is sealed; an external single segment must wait for return')

        time_issue = self._time_issue(case, day)
        if time_issue is not None:
            issues.append(time_issue)

        if case.kind == KIND_CONTINUITY and not continuity:
            issues.append('two witness holes are not on one continuous piece')

        if arrangement == ARRANGEMENT_CONTINUOUS:
            if not full_roll:
                issues.append('continuous guarantee needs the whole roll on one piece')
            if case.require_head and not self._has_imprint(ribbon, strip):
                issues.append('the print head is only inspectable on the original roll')
        elif arrangement == ARRANGEMENT_SEGMENTED:
            if full_roll:
                issues.append('segmented delivery needs a cut sample, not the whole roll')
            if recipient not in self._approved_external:
                issues.append(f'{recipient!r} is not an approved external station')
            if case.kind == KIND_COLORANT and not case.small_segment_allowed:
                issues.append(f'case {case.number!r} does not allow taking a small segment')
            if case.require_head and not (
                    full_roll and self._has_imprint(ribbon, strip)):
                issues.append('the print head is not visible on the offered segment')
        else:
            issues.append(f'unknown arrangement: {arrangement}')
        return issues

    # -- permitting and read-back -----------------------------------------
    def permit(self, case_no: str, strip_id: str | None = None) -> Strip:
        """Mark the sample held for this case and protect it from other cuts.

        The sample must exist in the box the room actually received for the
        case.  Continuity cases must point at an uncut two-hole piece.
        """

        case = self._require_case(case_no)
        box = self._require_box_for_case(case_no)
        if strip_id is None:
            if len(box.strips) != 1:
                raise ValueError('choose a strip id; the received box holds several pieces')
            strip = box.strips[0]
        else:
            strip = self._find_strip(box, strip_id)
        ribbon = self._ribbons[strip.ribbon]

        if case.kind == KIND_CONTINUITY and not attest_continuous(self._ribbons, [strip]):
            raise ValueError('permitted sample must carry two witness holes on one continuous piece')
        if not self._is_full_roll(strip, ribbon) and not case.small_segment_allowed:
            raise ValueError('case does not allow taking a small segment')

        existing = self._permitted.get(case_no)
        if existing is not None and existing[1] != strip.id:
            raise ValueError(f'case {case_no!r} already holds a different permitted sample')
        owner = self._reservation(box, strip)
        if owner is not None and owner != case_no:
            raise ValueError(f'strip {strip.id!r} is already permitted to case {owner!r}')
        self._permitted[case_no] = (box.id, strip.id)
        self._reserved[(box.id, strip.id)] = case_no
        return strip

    def release(self, case_no: str) -> None:
        """Withdraw a case's permission so another case may use the piece."""

        self._require_case(case_no)
        permitted = self._permitted.pop(case_no, None)
        if permitted is not None:
            self._reserved.pop(permitted, None)

    def read_back(self, case_no: str) -> dict:
        """Read the permitted sample back from the box actually received."""

        case = self._require_case(case_no)
        box = self._require_box_for_case(case_no)
        permitted = self._permitted.get(case_no)
        if permitted is None:
            raise ValueError(f'case {case_no!r} has no permitted sample registered')
        box_id, strip_id = permitted
        if box_id != box.id:
            raise ValueError('permitted sample belongs to a box this case did not receive')
        strip = self._find_strip(box, strip_id)
        ribbon = self._ribbons[strip.ribbon]
        return {
            'case': case.number,
            'box': box.id,
            'strip': strip.id,
            'start': strip.start,
            'end': strip.end,
            'holes': list(strip.holes),
            'categories': sorted(categories_on(ribbon, strip.start, strip.end)),
        }

    # -- physical operations ----------------------------------------------
    def cut(self, case_no: str, boundary: int,
            strip_id: str | None = None) -> tuple[Strip, Strip]:
        """Cut a sample at ``boundary`` for a case allowed a small segment.

        The box must be unsealed, the cut is recorded, and a piece permitted to
        a different case may not be cut.
        """

        case = self._require_case(case_no)
        box = self._require_box_for_case(case_no)
        if box.sealed:
            raise ValueError('box is sealed; external single-segment checks must wait for return')
        if not case.small_segment_allowed:
            raise ValueError(f'case {case_no!r} does not allow taking a small segment')

        if strip_id is None:
            permitted = self._permitted.get(case_no)
            if permitted is not None:
                if permitted[0] != box.id:
                    raise ValueError('permitted sample belongs to another box')
                strip_id = permitted[1]
            elif len(box.strips) == 1:
                strip_id = box.strips[0].id
            else:
                raise ValueError('choose a piece to cut')

        strip = self._find_strip(box, strip_id)
        owner = self._reservation(box, strip)
        if owner is not None and owner != case_no:
            raise ValueError(f'strip {strip.id!r} is permitted to case {owner!r}')
        if any(cut.box == box.id and cut.strip == strip.id and cut.boundary == boundary
               for cut in self._cuts):
            raise ValueError('that cut has already been made')

        left, right = cut_strip(strip, boundary)
        remaining = tuple(s for s in box.strips if s.id != strip.id) + (left, right)
        self._replace_box(box.id, strips=remaining)
        self._cuts.append(Cut(box.id, strip.id, boundary))

        # The promised intact piece no longer exists; clear the permission so
        # the case must point at one of the new pieces before delivery.
        self._permitted.pop(case_no, None)
        self._reserved.pop((box.id, strip.id), None)
        return left, right

    def seal(self, box_id: str) -> None:
        self._require_box(box_id)
        self._replace_box(box_id, sealed=True)

    def return_roll(self, box_id: str) -> None:
        """The sealed roll comes back so external checks may resume."""

        box = self._require_box(box_id)
        if not box.sealed:
            raise ValueError(f'box {box_id!r} is not sealed')
        out = self._out.pop(box_id, None)
        if out is None:
            self._replace_box(box_id, sealed=False)
            return
        self._replace_box(box_id, sealed=False, strips=box.strips + (out,))

    # -- delivery ----------------------------------------------------------
    def deliver(self, case_no: str, strip_id: str, recipient: str,
                inventory: Inventory, arrangement: str,
                day: int | None = None) -> Delivery:
        if case_no in self._deliveries:
            raise ValueError(f'case {case_no!r} has already received a sample')
        case = self._require_case(case_no)
        box = self._require_box_for_case(case_no)
        strip = self._find_strip(box, strip_id)
        ribbon = self._ribbons[strip.ribbon]

        issues = self._piece_issues(
            case, recipient, inventory, box, strip, arrangement, box.sealed, day)
        if issues:
            raise ValueError('; '.join(issues))

        continuity = (case.kind == KIND_CONTINUITY
                      and attest_continuous(self._ribbons, [strip]))
        categories = categories_on(ribbon, strip.start, strip.end)

        if arrangement == ARRANGEMENT_CONTINUOUS:
            # The whole roll physically goes to the in-house room and the box is
            # sealed; external single segments must wait until it is returned.
            remaining = tuple(s for s in box.strips if s.id != strip.id)
            self._out[box.id] = strip
            self._replace_box(box.id, sealed=True, strips=remaining)
        else:
            # A cut sample physically leaves the box.
            remaining = tuple(s for s in box.strips if s.id != strip.id)
            self._replace_box(box.id, strips=remaining)
        self._permitted.pop(case_no, None)
        self._reserved.pop((box.id, strip.id), None)

        delivery = Delivery(
            case=case.number,
            box=box.id,
            sample=strip,
            categories=tuple(sorted(categories)),
            recipient=recipient,
            roster=inventory.revision,
            arrangement=arrangement,
            continuity_witnessed=continuity,
            day=day,
        )
        self._deliveries[case_no] = delivery
        return delivery

    def fetch(self, case_no: str) -> Delivery:
        """The customer presents the case number and gets the genuine piece."""

        if case_no not in self._deliveries:
            raise KeyError(f'case {case_no!r} has no delivered inspection piece')
        delivery = self._deliveries[case_no]
        if delivery.fetched:
            return delivery
        delivery = replace(delivery, fetched=True)
        self._deliveries[case_no] = delivery
        return delivery

    # -- post-handover query ----------------------------------------------
    def available(self, case_no: str, recipient: str, inventory: Inventory,
                  day: int | None = None,
                  arrangement: str | None = None) -> dict:
        """What ``recipient`` can still receive for this case, right now.

        Reflects the physical state after any earlier cut, handover, or seal:
        a roll whose two holes have been split no longer attests continuity,
        a sealed roll cannot yield an external single segment until returned,
        and a piece permitted to another case is protected from this one.

        If an existing piece cannot be delivered but a fresh end cut could be
        (for a case allowing small segments on an unsealed roll), the result
        reports ``requires_cut`` with the feasible boundaries.
        """

        case = self._require_case(case_no)
        box = self._require_box_for_case(case_no)
        arrangement = arrangement or self._infer_arrangement(recipient)

        samples = []
        can_receive = False
        for strip in box.strips:
            ribbon = self._ribbons[strip.ribbon]
            issues = self._piece_issues(
                case, recipient, inventory, box, strip, arrangement, box.sealed, day)
            samples.append({
                'strip': strip.id,
                'start': strip.start,
                'end': strip.end,
                'holes': list(strip.holes),
                'categories': sorted(categories_on(ribbon, strip.start, strip.end)),
                'receivable': not issues,
                'issues': issues,
            })
            can_receive = can_receive or not issues

        feasible_cuts = []
        requires_cut = False
        if not can_receive and arrangement == ARRANGEMENT_SEGMENTED:
            for strip in box.strips:
                if box.sealed or self._reservation(box, strip) not in (None, case_no):
                    continue
                for boundary in range(strip.start + 1, strip.end):
                    left, right = cut_strip(strip, boundary)
                    for piece in (left, right):
                        piece_issues = self._piece_issues(
                            case, recipient, inventory, box, piece,
                            ARRANGEMENT_SEGMENTED, box.sealed, day)
                        if not piece_issues:
                            feasible_cuts.append({
                                'boundary': boundary,
                                'piece': piece.id,
                                'start': piece.start,
                                'end': piece.end,
                                'holes': list(piece.holes),
                            })
                            requires_cut = True
                            can_receive = True

        if can_receive and requires_cut:
            reason = 'a fresh cut is needed and one is feasible'
        elif can_receive:
            reason = 'an existing piece is deliverable'
        elif not samples:
            reason = ('roll is sealed and out; wait for its return' if box.sealed
                      else 'the box holds no pieces (handed over)')
        elif box.sealed:
            reason = 'roll is sealed; an external single segment must wait for return'
        else:
            reason = 'no remaining piece satisfies the case and the recipient'

        return {
            'case': case_no,
            'box': box.id,
            'sealed': box.sealed,
            'arrangement': arrangement,
            'can_receive': can_receive,
            'requires_cut': requires_cut,
            'feasible_cuts': feasible_cuts,
            'samples': samples,
            'reason': reason,
        }
