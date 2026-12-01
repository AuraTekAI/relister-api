"""POST /api/vehicle-listing/fb-snapshot/ must never 500 on over-long free text.

Perth City Subaru's backlog was invisible to the admin because the extension's
snapshot push carried a reason_detail longer than the 255-char column and the
whole sync failed with HTTP 500 (DataError on Postgres). Values are clipped to
their column limits now.

Run: python src/manage.py test VehicleListing.tests_fb_snapshot_sync --settings=relister.settings_test
"""
import json

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from VehicleListing.models import (
    ExtensionSyncStatus, FacebookListingSnapshot, UnpublishedListingSnapshot, VehicleListing,
)


class FacebookSnapshotSyncLengthTests(TestCase):
    def setUp(self):
        self.dealer = User.objects.create_user(email='dealer@example.com', password='x')
        self.listing = VehicleListing.objects.create(user=self.dealer, list_id='L1', seller_profile_id='S1')
        self.client = APIClient()
        self.client.force_authenticate(user=self.dealer)
        self.url = reverse('sync_facebook_listing_snapshot')

    def _post(self, body):
        return self.client.post(self.url, data=json.dumps(body), content_type='application/json')

    def test_over_long_reason_detail_and_status_detail_are_clipped_not_500(self):
        long_reason = 'x' * 1000
        long_status = 's' * 1000
        r = self._post({
            'mode': 'gumtree',
            'status': 'ok',
            'status_detail': long_status,
            'extension_version': 'v' * 100,
            'listings': [],
            'unpublished': [{
                'listing_id': self.listing.id, 'title': 't' * 900, 'price': '1' * 100,
                'images_count': 3, 'reason': 'FAILED_HIDDEN', 'reason_detail': long_reason,
            }],
        })
        self.assertEqual(r.status_code, 200, r.content)
        row = UnpublishedListingSnapshot.objects.get(user=self.dealer)
        self.assertEqual(len(row.reason_detail), 255)
        self.assertEqual(row.reason_detail, long_reason[:255])
        self.assertEqual(len(row.title), 500)
        self.assertEqual(len(row.price), 64)
        self.assertEqual(row.listing_id, self.listing.id)
        st = ExtensionSyncStatus.objects.get(user=self.dealer)
        self.assertEqual(len(st.status_detail), 255)
        self.assertEqual(len(st.extension_version), 32)
        self.assertEqual(st.unpublished_count, 1)

    def test_long_facebook_titles_are_clipped_too(self):
        r = self._post({
            'mode': 'gumtree', 'status': 'ok',
            'listings': [{'fb_listing_id': '1', 'title': 'f' * 900, 'price': 'p' * 100, 'fb_published_at': 1784321532}],
        })
        self.assertEqual(r.status_code, 200, r.content)
        fb = FacebookListingSnapshot.objects.get(user=self.dealer)
        self.assertEqual((len(fb.title), len(fb.price)), (500, 64))

    def test_empty_details_stay_null(self):
        r = self._post({'mode': 'gumtree', 'status': 'ok', 'status_detail': '', 'listings': [],
                        'unpublished': [{'listing_id': self.listing.id, 'title': 'Car', 'reason_detail': ''}]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(UnpublishedListingSnapshot.objects.get(user=self.dealer).reason_detail)
        self.assertIsNone(ExtensionSyncStatus.objects.get(user=self.dealer).status_detail)
