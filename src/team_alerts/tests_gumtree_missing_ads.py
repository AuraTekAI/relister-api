"""Daily Gumtree ⇄ database check: missing ads trigger an automatic re-sync;
ads still missing a day later alert admin once; [RESOLVED] when nothing is missing.

Run: python src/manage.py test team_alerts.tests_gumtree_missing_ads --settings=relister.settings_test
"""
import os
import tempfile
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from team_alerts import alerting
from team_alerts import gumtree_missing_ads_monitor as mm
from VehicleListing.models import GumtreeProfileListing, GumtreeSyncRun, VehicleListing

ADMIN = ['autorelister@gmail.com']


class GumtreeMissingAdsTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ctx = override_settings(
            ADMIN_ONLY=ADMIN, GUMTREE_MISSING_ALERT_HOURS=20, SIMPLE_DELAY_START_TIME=0, SIMPLE_DELAY_END_TIME=0,
            ALERT_STATE_FILE=os.path.join(self.tmp.name, 'alerts.json'), ALERT_REMIND_HOURS=24,
        )
        ctx.enable()
        self.addCleanup(ctx.disable)
        self.user = User.objects.create_user(email='dealer@example.com', password='x', dealership_name='Motoroo',
                                             is_approved=True, is_active=True)
        self.profile = GumtreeProfileListing.objects.create(
            user=self.user, url='https://www.gumtree.com.au/sellerprofile/555', profile_id='555', status='completed')
        self.now = timezone.now()
        self.resync = mock.MagicMock(return_value=(True, 'Started processing'))

    def _run(self, ids, hours_ago):
        run = GumtreeSyncRun.objects.create(user=self.user, seller_profile_id='555', outcome='success',
                                            fetched_count=len(ids), returned_list_ids=list(ids))
        GumtreeSyncRun.objects.filter(pk=run.pk).update(created_at=self.now - timedelta(hours=hours_ago))

    def _db(self, *list_ids):
        for lid in list_ids:
            VehicleListing.objects.create(user=self.user, list_id=lid, seller_profile_id='555', status='completed')

    def _check(self):
        with mock.patch.object(alerting, 'EmailMessage') as email_cls:
            email_cls.return_value.send.return_value = 1
            summary = mm.run_missing_ads_check(now=self.now, resync=self.resync)
        return summary, email_cls

    def test_all_ads_present_sends_nothing_and_does_not_resync(self):
        self._run(['1', '2'], hours_ago=1)
        self._db('1', '2')
        summary, email = self._check()
        self.assertEqual((summary['with_missing'], summary['alerts']), (0, 0))
        email.assert_not_called()
        self.resync.assert_not_called()

    def test_newly_missing_ad_is_resynced_but_not_alerted_yet(self):
        self._run(['1', '2', '3'], hours_ago=1)   # '3' returned today for the first time
        self._db('1', '2')
        summary, email = self._check()
        self.assertEqual((summary['with_missing'], summary['resynced'], summary['alerts']), (1, 1, 0))
        self.resync.assert_called_once_with(self.profile.url, self.user, source='manual')
        email.assert_not_called()

    def test_ad_still_missing_a_day_later_alerts_kaz_once_then_resolves(self):
        self._run(['1', '2', '3'], hours_ago=25)  # '3' was already returned yesterday
        self._run(['1', '2', '3'], hours_ago=1)   # ... and today, after yesterday's automatic re-check
        self._db('1', '2')
        summary, email = self._check()
        self.assertEqual(summary['alerts'], 1)
        email.assert_called_once()
        kwargs = email.call_args.kwargs
        self.assertEqual(kwargs['to'], ADMIN)
        self.assertEqual(kwargs['subject'], '[ALERT] Gumtree ads missing from the database — Motoroo')
        self.assertIn('Still missing after the automatic re-check: 3', kwargs['body'])
        # Still missing next run → suppressed, no second email.
        summary2, email2 = self._check()
        self.assertEqual(summary2['alerts'], 0)
        email2.assert_not_called()
        # The row appears → [RESOLVED].
        self._db('3')
        summary3, email3 = self._check()
        self.assertEqual(summary3['resolved'], 1)
        self.assertTrue(email3.call_args.kwargs['subject'].startswith('[RESOLVED]'))

    def test_ad_only_in_a_failed_run_is_not_counted(self):
        self._run(['1', '2'], hours_ago=25)
        GumtreeSyncRun.objects.create(user=self.user, seller_profile_id='555', outcome='failed', fetched_count=0)
        self._db('1', '2')
        summary, email = self._check()
        self.assertEqual((summary['with_missing'], summary['alerts']), (0, 0))
        email.assert_not_called()

    def test_unapproved_or_inactive_dealer_is_skipped(self):
        self._run(['1'], hours_ago=25)
        self._run(['1'], hours_ago=1)
        self.user.is_approved = False
        self.user.save(update_fields=['is_approved'])
        summary, email = self._check()
        self.assertEqual(summary['dealers'], 0)
        email.assert_not_called()
