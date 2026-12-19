"""A dealer who moves off Gumtree to a custom-domain feed (Cars for Sale and
the like) must stop being Gumtree-checked.

Motoroo (user 34) moved to carsforsale.com.au on 18 Dec 2026. Clearing
User.gumtree_dealarship_url did nothing, because check_gumtree_profile_relisting_task
loops over GumtreeProfileListing rows and never consults the user's feed
settings — so her dead profile kept being fetched three times a day, returning
0 ads and burning ZenRows credit.

Deleting the row is NOT the fix: VehicleListing.gumtree_profile is
on_delete=CASCADE, so deleting one dealer's row destroys their entire Gumtree
listing history (70 listings and 1,199 images in Motoroo's case).

Run: python src/manage.py test VehicleListing.tests_gumtree_custom_domain_skip --settings=relister.settings_test
"""
from unittest.mock import patch

from django.test import TestCase

from accounts.models import User
from VehicleListing.models import GumtreeProfileListing
from VehicleListing.tasks import (
    _gumtree_profiles_to_check,
    _on_custom_domain,
    retry_gumtree_profile_check,
)

CFS_URL = 'https://carsforsale.com.au/showroom/motoroo-wa-pty-ltd/pC2E5Jd9dE3IMJd1s7f3wA'


class CustomDomainSkipTests(TestCase):
    def _dealer(self, email, custom_domain_url=None):
        user = User.objects.create(email=email, is_approved=True)
        if custom_domain_url is not None:
            user.custom_domain_url = custom_domain_url
            user.save(update_fields=['custom_domain_url'])
        GumtreeProfileListing.objects.create(
            user=user, url='https://www.gumtree.com.au/web/s-user/1499778731277',
            profile_id='1499778731277', status='completed',
        )
        return user

    def test_dealer_on_custom_domain_is_not_checked(self):
        self._dealer('motoroosales1@example.com', custom_domain_url=CFS_URL)
        self.assertEqual(_gumtree_profiles_to_check(), [])

    def test_gumtree_only_dealer_is_still_checked(self):
        user = self._dealer('gumtree-dealer@example.com')
        kept = _gumtree_profiles_to_check()
        self.assertEqual([p.user_id for p in kept], [user.id])

    def test_blank_custom_domain_url_still_counts_as_gumtree(self):
        """Null and empty string both mean "no custom domain" in this schema."""
        for value in (None, '', '   '):
            with self.subTest(value=repr(value)):
                GumtreeProfileListing.objects.all().delete()
                User.objects.all().delete()
                user = self._dealer('blank@example.com', custom_domain_url=value)
                self.assertFalse(_on_custom_domain(user))
                self.assertEqual([p.user_id for p in _gumtree_profiles_to_check()], [user.id])

    def test_only_the_moved_dealer_is_skipped(self):
        moved = self._dealer('moved@example.com', custom_domain_url=CFS_URL)
        stayed = self._dealer('stayed@example.com')
        kept = {p.user_id for p in _gumtree_profiles_to_check()}
        self.assertEqual(kept, {stayed.id})
        self.assertNotIn(moved.id, kept)

    def test_the_dealers_listing_history_is_left_intact(self):
        """The guard must skip, never delete — the cascade is the whole reason
        this is solved in code instead of in the admin."""
        self._dealer('motoroosales1@example.com', custom_domain_url=CFS_URL)
        _gumtree_profiles_to_check()
        self.assertEqual(GumtreeProfileListing.objects.count(), 1)

    @patch('VehicleListing.tasks.get_gumtree_listings')
    def test_queued_retry_does_not_fire_after_the_move(self, mock_fetch):
        """A retry queued before the move must not bypass the guard."""
        user = self._dealer('motoroosales1@example.com', custom_domain_url=CFS_URL)
        profile = GumtreeProfileListing.objects.get(user=user)
        result = retry_gumtree_profile_check(profile.id, 1)
        self.assertEqual(result['status'], 'skipped_custom_domain')
        mock_fetch.assert_not_called()

    @patch('VehicleListing.tasks.get_gumtree_listings', return_value=(True, 'ok'))
    def test_retry_still_runs_for_a_gumtree_dealer(self, mock_fetch):
        user = self._dealer('gumtree-dealer@example.com')
        profile = GumtreeProfileListing.objects.get(user=user)
        retry_gumtree_profile_check(profile.id, 1)
        mock_fetch.assert_called_once()
