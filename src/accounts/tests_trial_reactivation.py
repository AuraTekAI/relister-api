"""Admin edits an expired trial's end date into the future → status goes back to trial.

Run: python src/manage.py test accounts.tests_trial_reactivation
"""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User


class TrialReactivationOnEndDateExtensionTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(email='admin@example.com', password='x')
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)
        self.user = User.objects.create_user(
            email='dealer@example.com', password='x', is_active=True,
            account_status='trial_expired',
            trial_start_date=timezone.now() - timedelta(days=40),
            trial_end_date=timezone.now() - timedelta(days=10),
        )
        self.url = reverse('users_detail', args=[self.user.id])

    def _patch(self, body):
        body = {'is_active': True, 'email': self.user.email, **body}
        return self.client.patch(self.url, data=body, format='json')

    def test_future_end_date_moves_expired_user_back_to_trial(self):
        new_end = timezone.now() + timedelta(days=14)
        r = self._patch({'trial_end_date': new_end.isoformat()})
        self.assertEqual(r.status_code, 200, r.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.account_status, 'trial')
        self.assertEqual(self.user.trial_end_date.replace(microsecond=0), new_end.replace(microsecond=0))
        # The response the webapp refreshes from already carries the new status.
        self.assertEqual(r.json()['data']['account_status'], 'trial')

    def test_past_end_date_keeps_user_expired(self):
        still_past = timezone.now() - timedelta(days=2)
        r = self._patch({'trial_end_date': still_past.isoformat()})
        self.assertEqual(r.status_code, 200, r.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.account_status, 'trial_expired')

    def test_explicit_status_in_same_patch_wins(self):
        new_end = timezone.now() + timedelta(days=14)
        r = self._patch({'trial_end_date': new_end.isoformat(), 'account_status': 'active'})
        self.assertEqual(r.status_code, 200, r.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.account_status, 'active')

    def test_non_expired_user_status_untouched(self):
        self.user.account_status = 'active'
        self.user.save(update_fields=['account_status'])
        r = self._patch({'trial_end_date': (timezone.now() + timedelta(days=30)).isoformat()})
        self.assertEqual(r.status_code, 200, r.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.account_status, 'active')

    def test_other_field_edit_does_not_change_expired_status(self):
        r = self._patch({'first_name': 'Sam'})
        self.assertEqual(r.status_code, 200, r.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.account_status, 'trial_expired')


class TrialEndDateEdgeCaseTests(TestCase):
    """Blank end date (trial that never ends) and an end date of today on a
    trial (re-expired that night with a second expiry email) are refused."""

    def setUp(self):
        self.admin = User.objects.create_superuser(email='admin@example.com', password='x')
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)
        self.user = User.objects.create_user(
            email='dealer@example.com', password='x', is_active=True,
            account_status='trial',
            trial_start_date=timezone.now() - timedelta(days=3),
            trial_end_date=timezone.now() + timedelta(days=11),
        )
        self.url = reverse('users_detail', args=[self.user.id])

    def _patch(self, body):
        body = {'is_active': True, 'email': self.user.email, **body}
        return self.client.patch(self.url, data=body, format='json')

    def _assert_unchanged(self):
        before = self.user.trial_end_date
        self.user.refresh_from_db()
        self.assertEqual(self.user.trial_end_date, before)
        self.assertEqual(self.user.account_status, 'trial')

    def test_blank_end_date_is_refused(self):
        r = self._patch({'trial_end_date': None})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('trial_end_date', str(r.content))
        self._assert_unchanged()

    def test_today_on_a_trial_is_refused(self):
        today = timezone.localdate().isoformat() + 'T00:00:00Z'  # what the webapp sends
        r = self._patch({'trial_end_date': today})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('after today', str(r.content))
        self._assert_unchanged()

    def test_past_date_on_a_trial_is_refused(self):
        r = self._patch({'trial_end_date': (timezone.now() - timedelta(days=1)).isoformat()})
        self.assertEqual(r.status_code, 400, r.content)
        self._assert_unchanged()

    def test_today_while_expiring_explicitly_is_allowed(self):
        today = timezone.localdate().isoformat() + 'T00:00:00Z'
        r = self._patch({'trial_end_date': today, 'account_status': 'trial_expired'})
        self.assertEqual(r.status_code, 200, r.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.account_status, 'trial_expired')

    def test_today_reactivating_an_expired_user_is_refused(self):
        self.user.account_status = 'trial_expired'
        self.user.save(update_fields=['account_status'])
        today = timezone.localdate().isoformat() + 'T00:00:00Z'
        r = self._patch({'trial_end_date': today, 'account_status': 'trial'})
        self.assertEqual(r.status_code, 400, r.content)

    def test_tomorrow_is_allowed(self):
        r = self._patch({'trial_end_date': (timezone.now() + timedelta(days=1)).isoformat()})
        self.assertEqual(r.status_code, 200, r.content)
