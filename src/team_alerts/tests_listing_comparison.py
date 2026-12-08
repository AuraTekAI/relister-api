"""Daily Gumtree ⇄ Facebook ad-by-ad comparison → one admin email per dealer
naming each car and its issue (missing on Facebook, unmatched on Facebook).

Photo counts are deliberately NOT compared — a slow or dropped upload can leave
fewer photos on Facebook and that listing is still valid — so there are tests
below proving a photo difference raises nothing, in either direction.

Run: python src/manage.py test team_alerts.tests_listing_comparison
"""
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from team_alerts import alerting
from team_alerts import listing_comparison_monitor as lc
from VehicleListing.models import (
    FacebookListingSnapshot, HostedImage, UnpublishedListingSnapshot, Vehicle, VehicleListing, VehicleListingImage,
)

ADMIN = ['autorelister@gmail.com']


def imgs(n):
    return [f"https://img.example/{i}.jpg" for i in range(n)]


class ListingComparisonTests(TestCase):
    def setUp(self):
        ctx = override_settings(ADMIN_ONLY=ADMIN, LISTING_COMPARE_SNAPSHOT_MAX_AGE_HOURS=24)
        ctx.enable()
        self.addCleanup(ctx.disable)
        self.dealer = User.objects.create_user(email='dealer@example.com', password='x', dealership_name='Motoroo')
        self.now = timezone.now()

    def _car(self, list_id, photos=10, fb_id=None, fb_photos=None, status='completed', make='Toyota', model='Corolla', **kw):
        vehicle = Vehicle.objects.create(make=make, model=model, year='2018')
        fields = dict(user=self.dealer, vehicle=vehicle, list_id=list_id, status=status, price='15990', images=imgs(photos),
                      listed_on=self.now - timedelta(days=2), facebook_listing_id=fb_id, facebook_photo_count=fb_photos)
        fields.update(kw)
        return VehicleListing.objects.create(**fields)

    def _fb(self, fb_id, matched=None, title='2018 Toyota Corolla', hours_ago=1):
        s = FacebookListingSnapshot.objects.create(user=self.dealer, fb_listing_id=fb_id, title=title, price='15990',
                                                   matched_listing=matched, mode='gumtree')
        FacebookListingSnapshot.objects.filter(pk=s.pk).update(synced_at=self.now - timedelta(hours=hours_ago))
        return s

    def _run(self):
        with mock.patch.object(alerting, 'EmailMessage') as email_cls:
            email_cls.return_value.send.return_value = 1
            summary = lc.run_listing_comparison(now=self.now)
        return summary, email_cls

    def test_everything_matching_sends_nothing(self):
        a = self._car('ad-1', photos=25, fb_id='f1', fb_photos=18)
        b = self._car('ad-2', photos=8, fb_id='f2', fb_photos=8)
        self._fb('f1', matched=a); self._fb('f2', matched=b)
        summary, email = self._run()
        email.assert_not_called()
        self.assertEqual(summary['issues'], 0)
        self.assertEqual(summary['dealers'], 1)

    def test_each_issue_is_named_in_one_email_per_dealer(self):
        missing = self._car('ad-missing', fb_id='gone', make='Mazda', model='CX-5')
        ok = self._car('ad-ok', photos=10, fb_id='f-ok', fb_photos=10)
        self._fb('f-ok', matched=ok)
        self._fb('f-stranger', matched=None, title='2015 Holden Commodore')
        summary, email = self._run()
        email.assert_called_once()
        kw = email.call_args.kwargs
        self.assertEqual(kw['to'], ADMIN)
        self.assertEqual(kw['subject'], '[ALERT] Listing mismatches — Motoroo: 2 issue(s)')
        body = kw['body']
        self.assertIn(f"2018 Mazda CX-5 (id {missing.id}, Gumtree ad ad-missing, FB id gone)", body)
        self.assertIn('NOT ON FACEBOOK (1)', body)
        self.assertIn('ON FACEBOOK BUT NOT MATCHED TO A GUMTREE AD (1)', body)
        self.assertIn('2015 Holden Commodore (FB id f-stranger', body)
        self.assertNotIn('Toyota Corolla', body)          # the correct car is not listed
        self.assertEqual(summary['emails'], 1)

    def test_photo_count_differences_are_never_reported(self):
        """A car present on both sides is fine whatever its photo count is: a
        slow or dropped upload (15 held, 10 attached) is a valid listing, and
        an older build that reported no count at all is not an issue either."""
        fewer = self._car('ad-fewer', photos=15, fb_id='f-fewer', fb_photos=10, make='Ford', model='Ranger')
        way_fewer = self._car('ad-few', photos=25, fb_id='f-few', fb_photos=2, make='Isuzu', model='D-Max')
        more = self._car('ad-more', photos=6, fb_id='f-more', fb_photos=9, make='Honda', model='CR-V')
        unknown = self._car('ad-unknown', photos=10, fb_id='f-unk', fb_photos=None, make='Kia', model='Sportage')
        none_at_all = self._car('ad-zero', photos=12, fb_id='f-zero', fb_photos=0, make='Subaru', model='Outback')
        for car in (fewer, way_fewer, more, unknown, none_at_all):
            self._fb(car.facebook_listing_id, matched=car)
        summary, email = self._run()
        email.assert_not_called()
        self.assertEqual(summary['issues'], 0)

    def test_the_email_never_mentions_photos(self):
        self._car('ad-missing', make='Mazda', model='CX-5')
        short = self._car('ad-short', photos=15, fb_id='f-short', fb_photos=10)
        self._fb('f-short', matched=short)
        _, email = self._run()
        body = email.call_args.kwargs['body'].lower()
        self.assertNotIn('photo', body)

    def test_match_by_stored_facebook_id_when_snapshot_is_unmatched(self):
        car = self._car('ad-1', photos=10, fb_id='f1', fb_photos=10)
        self._fb('f1', matched=None)   # extension could not match the title, but the id is ours
        _, email = self._run()
        email.assert_not_called()
        self.assertEqual(car.facebook_listing_id, 'f1')

    def test_missing_car_carries_the_extension_reason_or_manual_recovery(self):
        held = self._car('ad-held', make='Ford', model='Focus')
        UnpublishedListingSnapshot.objects.create(user=self.dealer, listing=held, reason='FAILED_HIDDEN',
                                                  reason_detail='Failed 2× — hidden until a manual retry')
        self._car('ad-recovery', status=lc.NEEDS_MANUAL_RECOVERY, make='Mazda', model='3')
        self._fb('f-other', matched=self._car('ad-ok', fb_id='f-other', fb_photos=10))
        _, email = self._run()
        body = email.call_args.kwargs['body']
        self.assertIn('Ford Focus', body)
        self.assertIn('Failed 2× — hidden until a manual retry', body)
        self.assertIn('Mazda 3', body)
        self.assertIn('needs manual recovery', body)
        self.assertIn('NOT ON FACEBOOK (2)', body)

    def test_failed_downloads_are_not_an_issue_either(self):
        """Photos that never downloaded used to feed the expected count; now
        they are simply ignored, so a car with failed slots still raises nothing."""
        car = self._car('ad-1', photos=10, fb_id='f1', fb_photos=7)
        hosted = HostedImage.objects.create(content_hash='h' * 64)
        for i in range(10):
            VehicleListingImage.objects.create(
                listing=car, source_url=f"https://img.example/{i}.jpg", position=i,
                status=VehicleListingImage.STATUS_READY if i < 7 else VehicleListingImage.STATUS_FAILED,
                hosted_image=hosted if i < 7 else None)
        self._fb('f1', matched=car)
        _, email = self._run()
        email.assert_not_called()

    def test_sold_and_pending_cars_are_not_expected_on_facebook(self):
        self._car('ad-sold', sales=True, status='sold')
        self._car('ad-pending', status='pending', listed_on=None)
        self._fb('f-x', matched=self._car('ad-ok', fb_id='f-x', fb_photos=10))
        _, email = self._run()
        email.assert_not_called()

    def test_stale_snapshot_is_skipped_not_reported_as_missing(self):
        car = self._car('ad-1', fb_id='f1', fb_photos=10)
        self._car('ad-2', fb_id='f2', fb_photos=10)   # would look missing against stale data
        self._fb('f1', matched=car, hours_ago=30)
        summary, email = self._run()
        email.assert_not_called()
        self.assertIn('h old', summary['skipped'][self.dealer.id])

    def test_dealer_without_snapshot_is_not_compared(self):
        self._car('ad-1', fb_id='f1', fb_photos=10)
        summary, email = self._run()
        email.assert_not_called()
        self.assertEqual(summary['dealers'], 0)

    def test_failed_send_is_counted_and_does_not_raise(self):
        self._car('ad-missing')
        self._fb('f-x', matched=self._car('ad-ok', fb_id='f-x', fb_photos=10))
        with mock.patch.object(alerting, 'EmailMessage') as email_cls:
            email_cls.return_value.send.return_value = 0
            summary = lc.run_listing_comparison(now=self.now)
        self.assertEqual(summary, {**summary, 'emails': 0, 'failed_sends': 1})


class FacebookIdPhotoCountEndpointTests(TestCase):
    """PATCH /api/vehicle-listing/facebook-id/ accepts the photo count the
    extension attached; absent → stored value kept; DELETE clears both."""

    def setUp(self):
        self.dealer = User.objects.create_user(email='dealer@example.com', password='x')
        self.car = VehicleListing.objects.create(user=self.dealer, list_id='ad-1', status='completed', images=imgs(10))
        self.client = APIClient()
        self.client.force_authenticate(user=self.dealer)
        self.url = reverse('update_vehicle_listing_facebook_id')

    def test_patch_stores_count_and_keeps_it_when_omitted(self):
        r = self.client.patch(self.url, {'id': self.car.id, 'facebook_listing_id': 'f1', 'facebook_photo_count': 18}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['data']['facebook_photo_count'], 18)
        self.car.refresh_from_db()
        self.assertEqual((self.car.facebook_listing_id, self.car.facebook_photo_count), ('f1', 18))
        r = self.client.patch(self.url, {'id': self.car.id, 'facebook_listing_id': 'f2'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.car.refresh_from_db()
        self.assertEqual((self.car.facebook_listing_id, self.car.facebook_photo_count), ('f2', 18))

    def test_invalid_count_is_400(self):
        for bad in (-1, 'ten', True, 2.5):
            r = self.client.patch(self.url, {'id': self.car.id, 'facebook_listing_id': 'f1', 'facebook_photo_count': bad}, format='json')
            self.assertEqual(r.status_code, 400, bad)

    def test_delete_clears_the_count_too(self):
        VehicleListing.objects.filter(pk=self.car.pk).update(facebook_listing_id='f1', facebook_photo_count=9)
        r = self.client.delete(self.url, {'id': self.car.id}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.car.refresh_from_db()
        self.assertEqual((self.car.facebook_listing_id, self.car.facebook_photo_count), (None, None))
