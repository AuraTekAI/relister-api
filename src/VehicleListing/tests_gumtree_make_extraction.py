"""Gumtree make/model extraction must keep multi-word brands intact.

Gumtree's "Make, Model" field glues the brand and model together
("Land Rover Range Rover Evoque") and the model is read off the ad title. The
scraper took only the FIRST word as the make, so "Land Rover" became
make="Land" — not a Facebook manufacturer, so the car dropped into Facebook's
generic "Other" category, whose form has no Mileage / Body Style / Condition /
Fuel Type / Transmission fields. That is why Rockingham Nissan's Range Rover
Evoque (listing 18749) failed three times with REQUIRED_FIELDS_EMPTY and those
dropdowns were logged as "not found": they were absent, not empty.

These tests exercise the real extraction block in gumtree_scraper by driving
get_gumtree_listing_details with a stubbed ZenRows response, so a future
refactor of that block cannot quietly reintroduce the split.

Run: python src/manage.py test VehicleListing.tests_gumtree_make_extraction --settings=relister.settings_test
"""
import json
from unittest import mock

from django.test import SimpleTestCase, override_settings

from VehicleListing import gumtree_scraper
from VehicleListing.make_normalizer import VALID_MAKES, normalize_make

# The canonical set is the source of truth for which brands exist, so these are
# derived rather than hand-listed: a brand added to VALID_MAKES later is then
# covered by the sweeps below automatically instead of silently going untested.
MULTI_WORD_MAKES = sorted(m for m in VALID_MAKES if ' ' in m)
SINGLE_WORD_MAKES = sorted(m for m in VALID_MAKES if ' ' not in m)


def vip_payload(make_model, title, *, make_field=None, odometer='60586'):
    """A minimal Gumtree init-data VIP response.

    Only the fields the make/model block reads are populated; everything else
    is left absent on purpose so the test fails loudly if the block starts
    depending on something new.
    """
    category_info = []
    if make_model is not None:
        category_info.append({'name': 'Make, Model', 'value': make_model})
    if make_field is not None:
        category_info.append({'name': 'Make', 'value': make_field})
    category_info.append({'name': 'Odometer', 'value': odometer})
    return {
        'categoryInfo': category_info,
        'adHeadingData': {'title': title},
        'description': 'A car.',
        'adPriceData': {'amount': 4200000},   # cents
        'adLocationData': {'suburb': 'Rockingham', 'state': 'WA'},
        'images': [],
    }


class ExtractionHelperTests(SimpleTestCase):
    """The normaliser the scraper now delegates to, on the reported inputs."""

    def test_the_reported_range_rover_evoque(self):
        # The exact values from listing 18749.
        make, model = normalize_make('Land', 'Rover Range Rover Evoque P200 R-Dynamic S')
        self.assertEqual(make, 'Land Rover')
        self.assertEqual(model, 'Range Rover Evoque P200 R-Dynamic S')

    def test_every_multi_word_brand_named_in_the_report(self):
        cases = [
            (('Land', 'Rover Range Rover Evoque P200'), ('Land Rover', 'Range Rover Evoque P200')),
            (('Alfa', 'Romeo Giulia Veloce'), ('Alfa Romeo', 'Giulia Veloce')),
            (('Aston', 'Martin DB11 V8'), ('Aston Martin', 'DB11 V8')),
            (('Great', 'Wall Steed Dual Cab'), ('Great Wall', 'Steed Dual Cab')),
        ]
        for (raw_make, raw_model), expected in cases:
            with self.subTest(make=raw_make):
                self.assertEqual(normalize_make(raw_make, raw_model), expected)

    def test_single_word_brands_are_returned_untouched(self):
        """The regression guard: the common path must not move."""
        cases = [
            (('Nissan', 'Navara SL D27'), ('Nissan', 'Navara SL D27')),
            (('Toyota', 'Corolla Ascent Sport'), ('Toyota', 'Corolla Ascent Sport')),
            (('Mazda', 'MAZDA3 NEO'), ('Mazda', 'MAZDA3 NEO')),
            (('Ford', 'Ranger XLT'), ('Ford', 'Ranger XLT')),
            (('BMW', '320i M Sport'), ('BMW', '320i M Sport')),
        ]
        for (raw_make, raw_model), expected in cases:
            with self.subTest(make=raw_make):
                self.assertEqual(normalize_make(raw_make, raw_model), expected)

    def test_an_unknown_brand_is_left_alone_rather_than_guessed(self):
        make, model = normalize_make('Wuling', 'Hongguang Mini')
        self.assertEqual(make, 'Wuling')
        self.assertEqual(model, 'Hongguang Mini')

    def test_a_blank_make_stays_blank(self):
        """Must not flip between None and '' — the change-detector compares these."""
        self.assertEqual(normalize_make(None, 'Navara'), (None, 'Navara'))
        self.assertEqual(normalize_make('', 'Navara'), ('', 'Navara'))


@override_settings(ZENROWS_API_KEY='test-key')
class GumtreeScraperExtractionTests(SimpleTestCase):
    """Drives the real make/model block inside get_gumtree_listing_details.

    ZenRows and Gumtree's JSON/XML content negotiation are patched out at the
    _parse_gumtree_init_data seam, so what is under test is the extraction
    block itself rather than the transport around it.
    """

    def _details(self, payload, listing_id='18749'):
        with mock.patch.object(gumtree_scraper, 'ZenRowsClient') as client_cls, \
             mock.patch.object(gumtree_scraper, '_parse_gumtree_init_data', return_value=payload):
            response = mock.Mock()
            response.status_code = 200
            client_cls.return_value.get.return_value = response
            result = gumtree_scraper.get_gumtree_listing_details(listing_id)
        self.assertIsNotNone(result, 'scraper returned None — stub payload no longer matches')
        return result

    def test_range_rover_evoque_end_to_end(self):
        """The exact listing that failed 3x with REQUIRED_FIELDS_EMPTY (18749)."""
        result = self._details(vip_payload(
            'Land Rover Range Rover Evoque',
            '2021 Land Rover Range Rover Evoque P200 R-Dynamic S',
        ))
        self.assertEqual(result.get('make'), 'Land Rover')
        self.assertEqual(result.get('model'), 'Range Rover Evoque P200 R-Dynamic S')

    def test_nissan_navara_end_to_end_is_unchanged(self):
        """Single-word brand — the common path must be untouched (18787)."""
        result = self._details(
            vip_payload('Nissan Navara', '2026 Nissan Navara SL D27', odometer='21'),
            listing_id='18787',
        )
        self.assertEqual(result.get('make'), 'Nissan')
        self.assertEqual(result.get('model'), 'Navara SL D27')

    def test_every_multi_word_brand_end_to_end(self):
        cases = [
            ('Alfa Romeo Giulia', '2020 Alfa Romeo Giulia Veloce', 'Alfa Romeo', 'Giulia Veloce'),
            ('Aston Martin DB11', '2019 Aston Martin DB11 V8', 'Aston Martin', 'DB11 V8'),
            ('Great Wall Steed', '2018 Great Wall Steed Dual Cab', 'Great Wall', 'Steed Dual Cab'),
        ]
        for make_model, title, want_make, want_model in cases:
            with self.subTest(make=want_make):
                result = self._details(vip_payload(make_model, title))
                self.assertEqual(result.get('make'), want_make)
                self.assertEqual(result.get('model'), want_model)

    def test_make_only_branch_does_not_leave_a_stray_brand_word_in_the_model(self):
        """The fallback branch reads Gumtree's dedicated "Make" field, which
        already holds the full brand. Dropping a fixed two words off the title
        left "Rover" stuck on the front of the model."""
        result = self._details(vip_payload(
            None,
            '2021 Land Rover Range Rover Evoque P200 R-Dynamic S',
            make_field='Land Rover',
        ))
        self.assertEqual(result.get('make'), 'Land Rover')
        self.assertEqual(result.get('model'), 'Range Rover Evoque P200 R-Dynamic S')

    def test_make_only_branch_with_a_single_word_make_is_unchanged(self):
        result = self._details(
            vip_payload(None, '2026 Nissan Navara SL D27', make_field='Nissan'),
            listing_id='18787',
        )
        self.assertEqual(result.get('make'), 'Nissan')
        self.assertEqual(result.get('model'), 'Navara SL D27')


class BothConditionsHelperSweepTests(SimpleTestCase):
    """The two conditions the fix must satisfy, swept over the whole brand set.

    Condition A — a SINGLE-word make must still be accepted and come out
    untouched (this is the overwhelmingly common path: 119 of the 128 canonical
    brands, and every car that was already working).

    Condition B — a MULTI-word make must be reassembled, with the borrowed
    words removed from the model so no word is lost or duplicated.
    """

    def test_condition_a_every_single_word_make_passes_through_unchanged(self):
        """All 119 single-word brands, make AND model byte-identical."""
        for make in SINGLE_WORD_MAKES:
            model = 'Some Model GT 2.0T'
            with self.subTest(make=make):
                self.assertEqual(normalize_make(make, model), (make, model))

    def test_condition_b_every_multi_word_make_is_reassembled(self):
        """All 9 multi-word brands, fed in the broken shape the scraper produced.

        The input mimics exactly what Gumtree + the old split produced: the
        first word of the brand as the make, the remaining brand words glued to
        the front of the model.
        """
        for make in MULTI_WORD_MAKES:
            brand_words = make.split()
            broken_make = brand_words[0]
            broken_model = ' '.join(brand_words[1:]) + ' Some Model GT'
            with self.subTest(make=make):
                got_make, got_model = normalize_make(broken_make, broken_model)
                self.assertEqual(got_make, make)
                self.assertEqual(got_model, 'Some Model GT')

    def test_no_word_is_ever_lost_or_duplicated(self):
        """Token conservation: make + model must hold exactly the same words
        going out as coming in, in the same order. This is what proves the fix
        MOVES the borrowed word rather than copying or dropping it — the two
        ways this kind of change goes wrong ("Rover Range Rover" duplicated, or
        a model word silently eaten)."""
        for make in MULTI_WORD_MAKES + SINGLE_WORD_MAKES:
            brand_words = make.split()
            broken_make = brand_words[0]
            broken_model = ' '.join(brand_words[1:] + ['Model', 'X']).strip()
            with self.subTest(make=make):
                before = (broken_make + ' ' + broken_model).split()
                got_make, got_model = normalize_make(broken_make, broken_model)
                after = (got_make + ' ' + got_model).split()
                self.assertEqual(before, after, f'tokens changed for {make}')

    def test_normalisation_is_idempotent(self):
        """Running it on an ALREADY-correct row must be a no-op.

        This matters beyond tidiness: the Gumtree change-detector compares the
        stored make/model against the freshly-scraped pair, and any difference
        sets is_changed=True, which makes the extension delete and republish
        the car. A non-idempotent normaliser would flag every multi-word-brand
        car as "changed" on every single scrape, deleting and re-posting it
        daily forever.
        """
        for make in MULTI_WORD_MAKES + SINGLE_WORD_MAKES:
            model = 'Model X'
            with self.subTest(make=make):
                once = normalize_make(make, model)
                twice = normalize_make(*once)
                self.assertEqual(once, twice)
                self.assertEqual(once, (make, model))

    def test_a_model_that_begins_with_a_brand_word_is_not_eaten(self):
        """"Range Rover Evoque" legitimately contains "Rover". Normalising
        "Land Rover" must not then also swallow the model's own "Rover"."""
        got_make, got_model = normalize_make('Land', 'Rover Range Rover Evoque P200')
        self.assertEqual(got_make, 'Land Rover')
        self.assertEqual(got_model, 'Range Rover Evoque P200')
        # Exactly one "Rover" consumed — the model keeps its own.
        self.assertEqual(got_model.split().count('Rover'), 1)

    def test_an_unknown_two_word_make_is_not_invented(self):
        """A brand we do not know must be left alone, not guessed at."""
        got_make, got_model = normalize_make('Wuling', 'Hongguang Mini EV')
        self.assertEqual(got_make, 'Wuling')
        self.assertEqual(got_model, 'Hongguang Mini EV')

    def test_casing_and_spacing_from_the_source_are_canonicalised(self):
        """Gumtree free text is inconsistent; Facebook needs its exact spelling."""
        for raw_make, raw_model, expected_make, expected_model in [
            ('land', 'Rover Evoque', 'Land Rover', 'Evoque'),
            ('LAND', 'ROVER Evoque', 'Land Rover', 'Evoque'),
            ('  Land  ', 'Rover Evoque', 'Land Rover', 'Evoque'),
            ('alfa', 'romeo Giulia', 'Alfa Romeo', 'Giulia'),
            ('ASTON', 'martin DB11', 'Aston Martin', 'DB11'),
        ]:
            with self.subTest(raw_make=raw_make):
                self.assertEqual(
                    normalize_make(raw_make, raw_model),
                    (expected_make, expected_model),
                )

    def test_make_with_no_model_text(self):
        """A single-word make and an empty model must not crash or borrow."""
        self.assertEqual(normalize_make('Nissan', ''), ('Nissan', ''))

    def test_multi_word_make_split_with_nothing_else_in_the_model(self):
        """make="Land", model="Rover" — the brand and nothing more."""
        self.assertEqual(normalize_make('Land', 'Rover'), ('Land Rover', ''))


@override_settings(ZENROWS_API_KEY='test-key')
class BothConditionsEndToEndTests(SimpleTestCase):
    """The same two conditions, through the real scraper, on BOTH branches.

    Branch 1 — Gumtree sends the combined "Make, Model" field (what fired for
    the Evoque). Branch 2 — Gumtree sends only its separate "Make" field.
    """

    def _details(self, payload, listing_id='18749'):
        with mock.patch.object(gumtree_scraper, 'ZenRowsClient') as client_cls, \
             mock.patch.object(gumtree_scraper, '_parse_gumtree_init_data', return_value=payload):
            response = mock.Mock()
            response.status_code = 200
            client_cls.return_value.get.return_value = response
            result = gumtree_scraper.get_gumtree_listing_details(listing_id)
        self.assertIsNotNone(result, 'scraper returned None — stub payload no longer matches')
        return result

    # ---- Branch 1: the combined "Make, Model" field ----

    def test_combined_field_single_word_makes(self):
        for make in ['Nissan', 'Toyota', 'Mazda', 'Ford', 'BMW', 'Hyundai', 'Kia', 'Audi']:
            with self.subTest(make=make):
                result = self._details(vip_payload(
                    f'{make} Someplace',
                    f'2024 {make} Someplace Sport Auto',
                ))
                self.assertEqual(result.get('make'), make)
                self.assertEqual(result.get('model'), 'Someplace Sport Auto')

    def test_combined_field_every_multi_word_make(self):
        for make in MULTI_WORD_MAKES:
            with self.subTest(make=make):
                result = self._details(vip_payload(
                    f'{make} Someplace',
                    f'2024 {make} Someplace Sport Auto',
                ))
                self.assertEqual(result.get('make'), make)
                self.assertEqual(result.get('model'), 'Someplace Sport Auto')

    # ---- Branch 2: the separate "Make" field only ----

    def test_make_only_field_single_word_makes(self):
        for make in ['Nissan', 'Toyota', 'Mazda', 'Ford', 'BMW']:
            with self.subTest(make=make):
                result = self._details(vip_payload(
                    None,
                    f'2024 {make} Someplace Sport Auto',
                    make_field=make,
                ))
                self.assertEqual(result.get('make'), make)
                self.assertEqual(result.get('model'), 'Someplace Sport Auto')

    def test_make_only_field_every_multi_word_make(self):
        for make in MULTI_WORD_MAKES:
            with self.subTest(make=make):
                result = self._details(vip_payload(
                    None,
                    f'2024 {make} Someplace Sport Auto',
                    make_field=make,
                ))
                self.assertEqual(result.get('make'), make)
                self.assertEqual(result.get('model'), 'Someplace Sport Auto')

    # ---- The two reported listings, verbatim ----

    def test_listing_18749_range_rover_evoque(self):
        result = self._details(vip_payload(
            'Land Rover Range Rover Evoque',
            '2021 Land Rover Range Rover Evoque P200 R-Dynamic S',
        ))
        self.assertEqual(result.get('make'), 'Land Rover')
        self.assertEqual(result.get('model'), 'Range Rover Evoque P200 R-Dynamic S')

    def test_listing_18787_nissan_navara(self):
        result = self._details(
            vip_payload('Nissan Navara', '2026 Nissan Navara SL D27', odometer='21'),
            listing_id='18787',
        )
        self.assertEqual(result.get('make'), 'Nissan')
        self.assertEqual(result.get('model'), 'Navara SL D27')
        # The 21 km reading is stored untouched — the 400 km floor is applied
        # only when filling Facebook's form, in the extension.
        self.assertEqual(result.get('mileage'), 21)

    # ---- Degenerate inputs must not raise ----

    def test_no_make_at_all_does_not_crash(self):
        result = self._details(vip_payload(None, '2024 Mystery Car Sport'))
        self.assertIsNone(result.get('make'))

    def test_a_one_word_title_does_not_crash(self):
        result = self._details(vip_payload('Nissan Navara', 'Navara'))
        self.assertEqual(result.get('make'), 'Nissan')
