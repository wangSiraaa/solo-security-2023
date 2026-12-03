"""Behavioural tests for the ribbon and warranty-room model.

Every case here is synthetic: cells, plates, holes, and imprints are self-made
records, and no external service is contacted.
"""

import unittest
from pathlib import Path

from grantmap.inventory import Inventory, Permission, Role, Service
from grantmap import ribbon as rb
from grantmap import warranty as wr

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE.parent / 'examples' / 'warranty.json'


def _inventory():
    roles = {
        'full': Role('full', (), (
            Permission('plain', 'read'),
            Permission('dense', 'read'),
            Permission('head', 'read'),
        )),
        'plain': Role('plain', (), (Permission('plain', 'read'),)),
    }
    services = {
        'intake': Service('intake', 'north', ('full',)),
        'head-shop': Service('head-shop', 'north', ('full',)),
        'external': Service('external', 'south', ('plain',)),
        'plain-clerk': Service('plain-clerk', 'south', ('plain',)),
    }
    return Inventory('roster-1', services, roles)


def _three_cell():
    return rb.Ribbon(
        'three',
        (
            rb.Cell(0, ('plain',), True),
            rb.Cell(1, ('plain',)),
            rb.Cell(2, ('plain',), True),
        ),
        (rb.Imprint('back-print', 'dense', 1, head=rb.HEAD_BACKWARD, rewound=True),),
    )


def _clean_plain_roll():
    # Five plain cells so a 0..2 sample is a segment, not the whole roll.
    return rb.Ribbon(
        'plain-spare',
        (rb.Cell(0, ('plain',), True), rb.Cell(1, ('plain',)), rb.Cell(2, ('plain',), True),
         rb.Cell(3, ('plain',)), rb.Cell(4, ('plain',))),
        (),
    )


class RibbonReadingTests(unittest.TestCase):
    def test_history_beats_one_pass(self):
        roll = _three_cell()
        # The middle cell was pressed while winding back; one forward pass
        # at end of shift misses it.
        self.assertEqual(rb.pass_categories(roll, 0, 2), frozenset({'plain'}))
        self.assertEqual(rb.categories_on(roll, 0, 2), frozenset({'plain', 'dense'}))

    def test_later_press_does_not_erase_earlier_mark(self):
        roll = rb.Ribbon(
            'twice',
            (rb.Cell(0, ()),),
            (
                rb.Imprint('first', 'dense', 0, head=rb.HEAD_BACKWARD),
                rb.Imprint('second', 'plain', 0),
            ),
        )
        self.assertEqual(rb.categories_on(roll, 0, 0), frozenset({'dense', 'plain'}))
        self.assertEqual(rb.print_count(roll, 0, 'dense'), 1)
        self.assertEqual(rb.print_count(roll, 0, 'plain'), 1)

    def test_blank_spare_has_no_marks(self):
        blank = rb.Ribbon(
            'blank',
            (rb.Cell(0, (), True), rb.Cell(1), rb.Cell(2, (), True)),
            (),
        )
        self.assertEqual(rb.categories_on(blank, 0, 2), frozenset())

    def test_locate_sample_pins_a_unique_span(self):
        roll = rb.Ribbon(
            'unique',
            (rb.Cell(0, ('plain',)), rb.Cell(1, ('dense',)),
             rb.Cell(2, ('head',))),
            (),
        )
        self.assertEqual(rb.locate_sample(roll, ['plain', 'dense', 'head']), (0, 2))

    def test_locate_sample_rejects_ambiguous(self):
        # Repeated plain cells make a plain-only fingerprint point at many
        # spans; a sample must then be pinned by the physical strip, not by
        # the visible categories alone.
        roll = _three_cell()
        with self.assertRaises(ValueError):
            rb.locate_sample(roll, ['plain'])
        with self.assertRaises(ValueError):
            rb.locate_sample(roll, ['plain', 'dense'])

    def test_cut_splits_holes_and_cannot_be_repaired(self):
        roll = _three_cell()
        whole = rb.Strip('whole', 'three', 0, 2, (0, 2))
        self.assertTrue(rb.attest_continuous({'three': roll}, [whole]))
        left, right = rb.cut_strip(whole, 1)
        self.assertEqual(left.holes, (0,))
        self.assertEqual(right.holes, (2,))
        self.assertFalse(rb.attest_continuous({'three': roll}, [left, right]))
        self.assertFalse(rb.contiguous({'three': roll}, [left, right]))

    def test_two_holes_on_one_piece_still_continuous_after_small_cut(self):
        roll = rb.Ribbon(
            'four',
            (rb.Cell(0, (), True), rb.Cell(1), rb.Cell(2, (), True), rb.Cell(3)),
            (),
        )
        whole = rb.Strip('w', 'four', 0, 3, (0, 2))
        left, right = rb.cut_strip(whole, 2)   # take the tail cell
        self.assertTrue(rb.attest_continuous({'four': roll}, [left]))
        self.assertFalse(rb.attest_continuous({'four': roll}, [right]))


class RosterTests(unittest.TestCase):
    def test_read_scope_is_effective_read(self):
        inv = _inventory()
        self.assertEqual(wr.readable_categories(inv, 'external'), frozenset({'plain'}))
        self.assertEqual(
            wr.readable_categories(inv, 'intake'), frozenset({'plain', 'dense', 'head'}))

    def test_recipients_by_actual_history(self):
        inv = _inventory()
        # Eligible = every service that can read all carried categories.
        self.assertEqual(
            wr.eligible_recipients(inv, ['plain']),
            ('external', 'head-shop', 'intake', 'plain-clerk'))
        # Restrict to approved external stations for the shipment decision.
        self.assertEqual(
            wr.eligible_recipients(inv, ['plain'], approved=['external']),
            ('external',))
        self.assertEqual(wr.eligible_recipients(inv, ['plain', 'dense'], approved=['external']), ())

    def test_counter_sells_one_arrangement_to_two_customers(self):
        season = wr.sell_arrangement(wr.ARRANGEMENT_CONTINUOUS, ['a', 'b'], day=2)
        self.assertEqual(season.customers, ('a', 'b'))
        with self.assertRaises(ValueError):
            wr.sell_arrangement(wr.ARRANGEMENT_CONTINUOUS, ['a'])
        with self.assertRaises(ValueError):
            wr.sell_arrangement(wr.ARRANGEMENT_CONTINUOUS, ['a', 'a'])

    def test_recipient_scope_is_read_effective_at_delivery(self):
        # A later roster that grants the external dense access does not
        # retroactively make an earlier delivery valid, and a narrower roster
        # at delivery time refuses it even though a newer one would allow it.
        narrow_roles = {
            'full': Role('full', (), (
                Permission('plain', 'read'), Permission('dense', 'read'))),
            'plain': Role('plain', (), (Permission('plain', 'read'),)),
        }
        earlier = Inventory('roster-old', {
            'external': Service('external', 'south', ('plain',)),
        }, narrow_roles)
        self.assertEqual(wr.readable_categories(earlier, 'external'), frozenset({'plain'}))
        later_roles = {
            'everything': Role('everything', (), (
                Permission('plain', 'read'), Permission('dense', 'read'))),
        }
        later = Inventory('roster-new', {
            'external': Service('external', 'south', ('everything',)),
        }, later_roles)
        self.assertEqual(
            wr.readable_categories(later, 'external'), frozenset({'plain', 'dense'}))
        # Delivery copies the effective roster id so the record names which
        # scope authorised it.
        rolls = {'plain-spare': _clean_plain_roll()}
        room = wr.WarrantyRoom(rolls, approved_external=['external'])
        case = wr.Case('scope', wr.KIND_COLORANT, small_segment_allowed=True)
        box = wr.Box('spare-box', 'plain-spare',
                     (rb.Strip('seg', 'plain-spare', 0, 2, (0, 2)),))
        room.add_case(case)
        room.register_box(box)
        room.receive('scope', 'spare-box')
        delivery = room.deliver('scope', 'seg', 'external', earlier,
                                wr.ARRANGEMENT_SEGMENTED)
        self.assertEqual(delivery.roster, 'roster-old')

    def test_delivery_scope_is_the_one_in_force_not_a_later_one(self):
        # A plain-only external station is refused under the roster effective
        # today, even though a newer roster would later grant it dense access.
        today = Inventory('roster-today', {
            'external': Service('external', 'south', ('plain',)),
        }, {'plain': Role('plain', (), (Permission('plain', 'read'),))})
        later = Inventory('roster-later', {
            'external': Service('external', 'south', ('all',)),
        }, {'all': Role('all', (), (
            Permission('plain', 'read'), Permission('dense', 'read')))})
        rolls = {'three': _three_cell()}
        room = wr.WarrantyRoom(rolls, approved_external=['external'])
        case = wr.Case('mid', wr.KIND_COLORANT, small_segment_allowed=True)
        box = wr.Box('mid-box', 'three', (rb.Strip('mid', 'three', 1, 1, ()),))
        room.add_case(case)
        room.register_box(box)
        room.receive('mid', 'mid-box')
        with self.assertRaises(ValueError):
            room.deliver('mid', 'mid', 'external', today, wr.ARRANGEMENT_SEGMENTED)
        # The later roster alone does not backfill a delivery that today's
        # scope forbade; re-checking shows it would have been allowed then.
        self.assertIn('dense', wr.readable_categories(later, 'external'))
        result = room.available('mid', 'external', later)
        self.assertTrue(result['can_receive'])


class WarrantyRoomTests(unittest.TestCase):
    def setUp(self):
        self.inv = _inventory()
        self.rolls = {
            'three': _three_cell(),
            'plain-spare': _clean_plain_roll(),
            'blank': rb.Ribbon(
                'blank',
                (rb.Cell(0, (), True), rb.Cell(1), rb.Cell(2, (), True)),
                ()),
        }
        self.room = wr.WarrantyRoom(self.rolls, approved_external=['external'])

    def _receive(self, case, box):
        self.room.add_case(case)
        if box.id not in self.room._boxes:
            self.room.register_box(box)
        self.room.receive(case.number, box.id)

    def test_read_back_reads_from_received_box(self):
        case = wr.Case('c1', wr.KIND_COLORANT, small_segment_allowed=True)
        box = wr.Box('spare-box', 'plain-spare',
                     (rb.Strip('seg', 'plain-spare', 0, 2, (0, 2)),))
        self.room.add_case(case)
        self.room.register_box(box)
        self.room.receive('c1', 'spare-box')
        self.room.permit('c1', 'seg')
        back = self.room.read_back('c1')
        self.assertEqual(back['box'], 'spare-box')
        self.assertEqual(back['categories'], ['plain'])
        self.assertEqual(back['holes'], [0, 2])

    def test_contaminated_middle_cannot_go_to_plain_clerk(self):
        # The received sample is the contaminated middle cell itself, whose
        # final forward pass would show plain.  History still exposes dense.
        case = wr.Case('c2', wr.KIND_COLORANT, small_segment_allowed=True)
        box = wr.Box('mid-box', 'three',
                     (rb.Strip('mid', 'three', 1, 1, ()),))
        self.room.add_case(case)
        self.room.register_box(box)
        self.room.receive('c2', 'mid-box')
        with self.assertRaises(ValueError):
            self.room.deliver('c2', 'mid', 'external', self.inv,
                              wr.ARRANGEMENT_SEGMENTED)
        result = self.room.available('c2', 'external', self.inv)
        self.assertFalse(result['can_receive'])
        self.assertIn("cannot read dense", result['samples'][0]['issues'][0])

    def test_clean_middle_still_needs_small_segment_qualification(self):
        # The received box is the whole roll.  Even after changing this case's
        # small-segment qualification, the whole roll is not a cut sample: a
        # real cut is still required, and manufacturer approval is no ship.
        case = wr.Case('c3', wr.KIND_COLORANT, small_segment_allowed=False,
                       manufacturer_approval=True)
        box = wr.Box('whole-box', 'plain-spare',
                     (rb.Strip('whole', 'plain-spare', 0, 4, (0, 2)),))
        self.room.add_case(case)
        self.room.register_box(box)
        self.room.receive('c3', 'whole-box')
        with self.assertRaises(ValueError):
            self.room.deliver('c3', 'whole', 'external', self.inv,
                              wr.ARRANGEMENT_SEGMENTED)
        self.room.set_small_segment('c3', True)
        result = self.room.available('c3', 'external', self.inv)
        self.assertTrue(result['requires_cut'])
        self.assertTrue(result['can_receive'])
        # Still cannot ship the whole roll as a small segment.
        with self.assertRaises(ValueError):
            self.room.deliver('c3', 'whole', 'external', self.inv,
                              wr.ARRANGEMENT_SEGMENTED)

    def test_manufacturer_approval_never_authorises_by_itself(self):
        case = wr.Case('c4', wr.KIND_COLORANT, small_segment_allowed=False,
                       manufacturer_approval=True)
        box = wr.Box('whole-box', 'plain-spare',
                     (rb.Strip('whole', 'plain-spare', 0, 4, (0, 2)),))
        self.room.add_case(case)
        self.room.register_box(box)
        self.room.receive('c4', 'whole-box')
        result = self.room.available('c4', 'external', self.inv)
        self.assertFalse(result['can_receive'])

    def test_continuity_requires_one_continuous_piece(self):
        case = wr.Case('c5', wr.KIND_CONTINUITY, small_segment_allowed=True)
        split = wr.Box('split-box', 'three', (
            rb.Strip('l', 'three', 0, 0, (0,)),
            rb.Strip('r', 'three', 1, 2, (2,)),
        ))
        self.room.add_case(case)
        self.room.register_box(split)
        self.room.receive('c5', 'split-box')
        result = self.room.available('c5', 'intake', self.inv)
        self.assertFalse(result['can_receive'])
        with self.assertRaises(ValueError):
            self.room.deliver('c5', 'l', 'intake', self.inv,
                              wr.ARRANGEMENT_CONTINUOUS)

    def test_whole_roll_continuous_delivery_seals_for_external(self):
        case = wr.Case('c6', wr.KIND_CONTINUITY)
        box = wr.Box('three-box', 'three',
                     (rb.Strip('whole', 'three', 0, 2, (0, 2)),))
        self.room.add_case(case)
        self.room.register_box(box)
        self.room.receive('c6', 'three-box')
        delivery = self.room.deliver('c6', 'whole', 'intake', self.inv,
                                     wr.ARRANGEMENT_CONTINUOUS)
        self.assertTrue(delivery.continuity_witnessed)
        self.assertTrue(self.room.box('three-box').sealed)
        # External single-segment urgent check must wait for the roll.
        result = self.room.available('c6', 'external', self.inv)
        self.assertEqual(result['reason'],
                         'roll is sealed and out; wait for its return')
        self.assertEqual(self.room.box('three-box').strips, ())
        # The continuity case itself never qualifies as a cut; use a
        # colourant case bound to the same returned roll to show the resume.
        colour = wr.Case('colour', wr.KIND_COLORANT, small_segment_allowed=True)
        self.room.add_case(colour)
        self.room.receive('colour', 'three-box')
        self.room.return_roll('three-box')
        result = self.room.available('colour', 'external', self.inv)
        self.assertTrue(result['requires_cut'])
        self.assertTrue(result['can_receive'])
        self.assertEqual(self.room.box('three-box').strips[0].id, 'whole')

    def test_normal_case_actually_delivers_a_sample(self):
        case = wr.Case('normal', wr.KIND_COLORANT, small_segment_allowed=True,
                       valid_from=1, valid_until=6)
        box = wr.Box('spare-box', 'plain-spare',
                     (rb.Strip('seg', 'plain-spare', 0, 2, (0, 2)),))
        self.room.add_case(case)
        self.room.register_box(box)
        self.room.receive('normal', 'spare-box')
        self.room.permit('normal', 'seg')
        delivery = self.room.deliver('normal', 'seg', 'external', self.inv,
                                     wr.ARRANGEMENT_SEGMENTED, day=3)
        self.assertEqual(delivery.categories, ('plain',))
        self.assertEqual(delivery.roster, 'roster-1')
        fetched = self.room.fetch('normal')
        self.assertTrue(fetched.fetched)
        self.assertEqual(fetched.sample.id, 'seg')

    def test_head_customer_then_external_on_same_roll(self):
        head = wr.Case('head', wr.KIND_CONTINUITY, small_segment_allowed=True,
                       require_head=True)
        ext = wr.Case('ext', wr.KIND_COLORANT, small_segment_allowed=True)
        box = wr.Box('three-box', 'three',
                     (rb.Strip('whole', 'three', 0, 2, (0, 2)),))
        self.room.add_case(head)
        self.room.add_case(ext)
        self.room.register_box(box)
        self.room.receive('head', 'three-box')
        self.room.receive('ext', 'three-box')

        # In-house head customer takes the whole roll first; it seals.
        self.room.deliver('head', 'whole', 'head-shop', self.inv,
                          wr.ARRANGEMENT_CONTINUOUS)
        # The external now sees only a sealed roll, despite needing an end today.
        result = self.room.available('ext', 'external', self.inv)
        self.assertFalse(result['can_receive'])
        # After return, the external can take an end cut of plain cells.
        self.room.return_roll('three-box')
        result = self.room.available('ext', 'external', self.inv)
        self.assertTrue(result['requires_cut'])
        self.assertTrue(result['can_receive'])

    def test_external_cuts_end_first_and_head_customer_loses_continuity(self):
        head = wr.Case('head', wr.KIND_CONTINUITY, small_segment_allowed=True,
                       require_head=True)
        ext = wr.Case('ext', wr.KIND_COLORANT, small_segment_allowed=True)
        box = wr.Box('three-box', 'three',
                     (rb.Strip('whole', 'three', 0, 2, (0, 2)),))
        self.room.add_case(head)
        self.room.add_case(ext)
        self.room.register_box(box)
        self.room.receive('head', 'three-box')
        self.room.receive('ext', 'three-box')

        self.room.cut('ext', 0, 'whole')  # take the plain end cell (hole 0)
        end = [strip for strip in self.room.box('three-box').strips
               if strip.start == 0][0]
        self.room.permit('ext', end.id)
        self.room.deliver('ext', end.id, 'external', self.inv,
                          wr.ARRANGEMENT_SEGMENTED)
        # The two witness holes are now on different pieces.
        result = self.room.available('head', 'head-shop', self.inv)
        self.assertFalse(result['can_receive'])
        for sample in result['samples']:
            self.assertIn('two witness holes are not on one continuous piece',
                          sample['issues'])

    def test_external_never_cuts_a_piece_permitted_to_another_case(self):
        ext = wr.Case('ext', wr.KIND_COLORANT, small_segment_allowed=True)
        box = wr.Box('spare-box', 'plain-spare',
                     (rb.Strip('seg', 'plain-spare', 0, 4, (0, 2)),))
        self.room.add_case(ext)
        self.room.register_box(box)
        self.room.receive('ext', 'spare-box')
        other = wr.Case('other', wr.KIND_COLORANT, small_segment_allowed=True)
        self.room.add_case(other)
        self.room.receive('other', 'spare-box')
        self.room.permit('other', 'seg')
        with self.assertRaises(ValueError):
            self.room.cut('ext', 1, 'seg')
        self.room.release('other')
        self.room.permit('ext', 'seg')
        left, right = self.room.cut('ext', 1, 'seg')
        self.assertEqual(self.room.cuts[0].boundary, 1)
        self.assertEqual(self.room.cuts[0].strip, 'seg')

    def test_two_ends_from_different_cases_never_combine(self):
        # Two customers each cut one end; neither may present both ends as one
        # continuous sample, and the head customer loses continuity.
        first = wr.Case('first', wr.KIND_COLORANT, small_segment_allowed=True)
        second = wr.Case('second', wr.KIND_COLORANT, small_segment_allowed=True)
        head = wr.Case('head', wr.KIND_CONTINUITY, small_segment_allowed=True,
                       require_head=True)
        box = wr.Box('three-box', 'three',
                     (rb.Strip('whole', 'three', 0, 2, (0, 2)),))
        self.room.register_box(box)
        for case in (first, second, head):
            self.room.add_case(case)
            self.room.receive(case.number, 'three-box')

        end_a, remainder = self.room.cut('first', 0, 'whole')
        middle, end_b = self.room.cut('second', 1, 'whole.R')
        self.assertEqual(end_a.holes, (0,))
        self.assertEqual(end_b.holes, (2,))
        self.assertFalse(
            rb.attest_continuous(self.rolls, [end_a, end_b]),
            'two photographed ends must never be spliced into one continuous sample',
        )
        result = self.room.available('head', 'head-shop', self.inv)
        self.assertFalse(result['can_receive'])
        for sample in result['samples']:
            self.assertIn('two witness holes are not on one continuous piece',
                          sample['issues'])


class SnapshotTests(unittest.TestCase):
    def test_example_parses_and_loops_agree(self):
        ribbons = rb.load_ribbons(EXAMPLE)
        self.assertIn('three-cell-roll', ribbons)
        three = ribbons['three-cell-roll']
        self.assertEqual(rb.hole_cells(three), (0, 2))
        self.assertEqual(rb.categories_on(three, 0, 2), frozenset({'plain-mark', 'dense-mark'}))
        self.assertEqual(rb.pass_categories(three, 0, 2), frozenset({'plain-mark'}))
        self.assertEqual(rb.categories_on(ribbons['blank-spare-roll'], 0, 2), frozenset())

    def test_description_of_strip_names_original_segment(self):
        ribbons = rb.load_ribbons(EXAMPLE)
        three = ribbons['three-cell-roll']
        strip = rb.Strip('mid', 'three-cell-roll', 0, 2, (0, 2))
        described = rb.describe_strip(three, strip)
        self.assertEqual(described['start'], 0)
        self.assertEqual(described['end'], 2)
        self.assertEqual(described['categories'], ['dense-mark', 'plain-mark'])


if __name__ == '__main__':
    unittest.main()
