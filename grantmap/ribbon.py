"""Physical model for self-made ribbon cells, plates, and imprint marks.

A ribbon is a sequence of numbered cells.  Plates ("tiles") carry a category
("字牌") and are pressed onto a cell; every press leaves a mark.  A mark made
earlier is not erased by a later press on the same cell, so the full imprint
history - not just the final pass - is what a segment actually carries.

Nothing here talks to a device: cells, plates and imprints are synthetic records.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

HEAD_FORWARD = 'forward'
HEAD_BACKWARD = 'backward'
_HEADS = (HEAD_FORWARD, HEAD_BACKWARD)


@dataclass(frozen=True)
class Cell:
    """One position on a ribbon.

    ``base`` holds categories already present when the roll was made (an
    unopened blank spare has none); ``hole`` marks a witness hole.
    """

    index: int
    base: tuple[str, ...] = ()
    hole: bool = False


@dataclass(frozen=True)
class Imprint:
    """One press: which category, which cell, the head direction, and whether
    the ribbon was subsequently wound back."""

    id: str
    category: str
    cell: int
    head: str = HEAD_FORWARD
    rewound: bool = False


@dataclass(frozen=True)
class Ribbon:
    id: str
    cells: tuple[Cell, ...]
    imprints: tuple[Imprint, ...]

    def span(self) -> tuple[int, int]:
        return 0, len(self.cells) - 1


@dataclass(frozen=True)
class Strip:
    """A physical piece cut from a ribbon, inclusive cell range.

    ``holes`` are the witness-hole cells physically present on this one piece.
    Two pieces are never one continuous strip, however their photos are arranged.
    """

    id: str
    ribbon: str
    start: int
    end: int
    holes: tuple[int, ...]

    def covers(self, index: int) -> bool:
        return self.start <= index <= self.end


# --------------------------------------------------------------------------
# Construction / validation
# --------------------------------------------------------------------------

def _cell_from_dict(item: dict) -> Cell:
    return Cell(
        index=int(item['index']),
        base=tuple(str(value) for value in item.get('base', [])),
        hole=bool(item.get('hole', False)),
    )


def _imprint_from_dict(item: dict) -> Imprint:
    head = str(item.get('head', HEAD_FORWARD))
    if head not in _HEADS:
        raise ValueError(f'unknown head direction: {head}')
    return Imprint(
        id=str(item['id']),
        category=str(item['category']),
        cell=int(item['cell']),
        head=head,
        rewound=bool(item.get('rewound', False)),
    )


def ribbon_from_dict(item: dict) -> Ribbon:
    cells = tuple(_cell_from_dict(value) for value in item['cells'])
    if not cells:
        raise ValueError(f'ribbon {item.get("id")!r} has no cells')
    indexes = [cell.index for cell in cells]
    if indexes != list(range(len(cells))):
        raise ValueError(f'ribbon {item["id"]!r} cells must run 0..n-1 without gaps')
    ids = [value['id'] for value in item.get('imprints', [])]
    if len(ids) != len(set(ids)):
        raise ValueError(f'ribbon {item["id"]!r} has duplicate imprint ids')
    imprints = tuple(_imprint_from_dict(value) for value in item.get('imprints', []))
    for imprint in imprints:
        if not 0 <= imprint.cell < len(cells):
            raise ValueError(f'imprint {imprint.id!r} points outside the ribbon')
    return Ribbon(str(item['id']), cells, imprints)


def load_ribbons(path: Path) -> dict[str, Ribbon]:
    raw = json.loads(path.read_text(encoding='utf-8'))
    ribbons: dict[str, Ribbon] = {}
    for item in raw.get('ribbons', []):
        ribbon = ribbon_from_dict(item)
        if ribbon.id in ribbons:
            raise ValueError(f'duplicate ribbon: {ribbon.id}')
        ribbons[ribbon.id] = ribbon
    return ribbons


# --------------------------------------------------------------------------
# Reading a segment
# --------------------------------------------------------------------------

def _check_range(ribbon: Ribbon, start: int, end: int) -> None:
    if not 0 <= start <= end < len(ribbon.cells):
        raise ValueError(
            f'range {start}..{end} is outside ribbon {ribbon.id!r} '
            f'(0..{len(ribbon.cells) - 1})'
        )


def interior(ribbon: Ribbon, start: int | None = None, end: int | None = None) -> tuple[int, int]:
    if start is None:
        start = 0
    if end is None:
        end = len(ribbon.cells) - 1
    _check_range(ribbon, start, end)
    return start, end


def categories_on(
    ribbon: Ribbon, start: int | None = None, end: int | None = None
) -> frozenset[str]:
    """Every category actually carried by ``start..end``, inclusively.

    Both intrinsic base categories and *all* imprint marks are included.  An
    earlier mark survives a later press on the same cell, and a mark made while
    winding back is still physically present.
    """

    start, end = interior(ribbon, start, end)
    seen = set()
    for cell in ribbon.cells[start:end + 1]:
        seen.update(cell.base)
    for imprint in ribbon.imprints:
        if start <= imprint.cell <= end:
            seen.add(imprint.category)
    return frozenset(seen)


def pass_categories(
    ribbon: Ribbon,
    start: int | None = None,
    end: int | None = None,
    head: str = HEAD_FORWARD,
) -> frozenset[str]:
    """Categories a single end-of-shift scan in one head direction would show.

    This is intentionally weaker than :func:`categories_on`: a mark left during a
    reverse pass (or by the other head direction) is missed.  Only use it to
    demonstrate what one pass overlooks, never to judge what a segment carries.
    """

    start, end = interior(ribbon, start, end)
    seen = set()
    for cell in ribbon.cells[start:end + 1]:
        seen.update(cell.base)
    for imprint in ribbon.imprints:
        if start <= imprint.cell <= end and imprint.head == head:
            seen.add(imprint.category)
    return frozenset(seen)


def print_count(ribbon: Ribbon, cell: int, category: str) -> int:
    """How many times ``category`` was pressed onto ``cell`` (marks accumulate)."""

    _check_range(ribbon, cell, cell)
    return sum(
        1 for imprint in ribbon.imprints
        if imprint.cell == cell and imprint.category == category
    )


def locate_sample(
    ribbon: Ribbon, observed: frozenset[str] | set[str] | tuple[str, ...] | list[str]
) -> tuple[int, int]:
    """Identify which segment of ``ribbon`` a warranty sample came from.

    A sample is described by the categories actually visible on it.  If the
    fingerprint matches several segments the sample is ambiguous and cannot be
    pinned to the original ribbon.
    """

    wanted = frozenset(observed)
    candidates = [
        (start, end)
        for start in range(len(ribbon.cells))
        for end in range(start, len(ribbon.cells))
        if categories_on(ribbon, start, end) == wanted
    ]
    if not candidates:
        raise ValueError(f'no segment of ribbon {ribbon.id!r} carries {sorted(wanted)}')
    if len(candidates) > 1:
        raise ValueError(
            f'sample on ribbon {ribbon.id!r} is ambiguous: it matches '
            f'{len(candidates)} segments'
        )
    return candidates[0]


def describe_strip(ribbon: Ribbon, strip: Strip) -> dict:
    """Say which segment of the original ribbon a received strip is, with the
    categories it actually carries (history, not just the final pass)."""

    if strip.ribbon != ribbon.id:
        raise ValueError(f'strip {strip.id!r} is not from ribbon {ribbon.id!r}')
    _check_range(ribbon, strip.start, strip.end)
    return {
        'strip': strip.id,
        'ribbon': ribbon.id,
        'start': strip.start,
        'end': strip.end,
        'categories': sorted(categories_on(ribbon, strip.start, strip.end)),
        'holes': list(strip.holes),
    }


# --------------------------------------------------------------------------
# Witness holes, cuts, continuity
# --------------------------------------------------------------------------

def hole_cells(ribbon: Ribbon) -> tuple[int, ...]:
    return tuple(cell.index for cell in ribbon.cells if cell.hole)


def has_two_holes(strip: Strip) -> bool:
    return len(strip.holes) >= 2


def attest_continuous(ribbons: dict[str, Ribbon], pieces: list[Strip] | tuple[Strip, ...]) -> bool:
    """Whether the pieces evidence *two witness holes on one continuous ribbon*.

    The continuity of holes must be witnessed on the physical object.  One
    uncut piece holding two holes qualifies.  Two or more pieces never do, even
    if their photographs abut: a cut broke the original ribbon and snapshots
    cannot be spliced back into a continuous sample.
    """

    if len(pieces) != 1:
        return False
    strip = pieces[0]
    ribbon = ribbons.get(strip.ribbon)
    if ribbon is None:
        return False
    if not 0 <= strip.start <= strip.end < len(ribbon.cells):
        return False
    if not has_two_holes(strip):
        return False
    # The holes must really be witness holes of that original ribbon and lie
    # on this one physical piece.
    original = hole_cells(ribbon)
    return all(index in original and strip.covers(index) for index in strip.holes)


def cut_strip(strip: Strip, boundary: int) -> tuple[Strip, Strip]:
    """Cut ``strip`` into ``start..boundary`` and ``boundary + 1..end``.

    ``boundary`` may be the first or last cell, so a single-cell end can be
    taken.  Holes stay with the physical piece that holds them.  Two
    single-hole ends are exactly what cannot be re-joined into a continuous
    sample.
    """

    if not strip.start <= boundary < strip.end:
        raise ValueError(
            f'boundary {boundary} does not split strip {strip.id!r} '
            f'({strip.start}..{strip.end})'
        )
    left = Strip(
        id=f'{strip.id}.L',
        ribbon=strip.ribbon,
        start=strip.start,
        end=boundary,
        holes=tuple(index for index in strip.holes if index <= boundary),
    )
    right = Strip(
        id=f'{strip.id}.R',
        ribbon=strip.ribbon,
        start=boundary + 1,
        end=strip.end,
        holes=tuple(index for index in strip.holes if index > boundary),
    )
    return left, right


def contiguous(ribbons: dict[str, Ribbon], pieces: list[Strip] | tuple[Strip, ...]) -> bool:
    """True only when the pieces are one uncut physical span of one ribbon."""

    if len(pieces) != 1:
        return False
    strip = pieces[0]
    ribbon = ribbons.get(strip.ribbon)
    if ribbon is None:
        return False
    return 0 <= strip.start <= strip.end < len(ribbon.cells)