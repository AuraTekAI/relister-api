"""Dealer data not refreshed for 24 h on a working day → admin alert via the
central sender (initial, reminder after 24 h, resolved); weekends skipped and
Monday looks back over the weekend for the extension.

Run: python src/manage.py test team_alerts.tests_stale_dealer_monitor
"""
import os
import tempfile
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

from django.test import TestCase, override_settings

from accounts.models import User
from team_alerts import alerting
from team_alerts import stale_dealer_monitor as sm
from VehicleListing.models import ExtensionSyncStatus, GumtreeProfileListing, GumtreeSyncRun

ADMIN = ['autorelister@gmail.com']
# Wednesday 2026-12-02 21:00 UTC = Thursday 08:00 Sydney (working day)
WED = datetime(2026, 12, 2, 21, 0, tzinfo=dt_timezone.utc)
# Saturday 2026-12-05 21:00 UTC = Sunday 08:00 Sydney
SAT = datetime(2026, 12, 5, 21, 0, tzinfo=dt_timezone.utc)
# Sunday 2026-12-06 21:00 UTC = Monday 08:00 Sydney
MON = datetime(2026, 12, 6, 21, 0, tzinfo=dt_timezone.utc)


class StaleDealerRuleTests(TestCase):
    def test_working_day_uses_sydney_calendar(self):
        self.assertTrue(sm.is_working_day(WED))
        self.assertFalse(sm.is_working_day(SAT))
        self.assertTrue(sm.is_working_day(MON))   # Sunday night UTC is Monday morning in Sydney

    def test_monday_extension_cutoff_reaches_over_the_weekend(self):
        self.assertEqual(sm.extension_cutoff(WED, 24, 72), WED - timedelta(hours=24))
        self.assertEqual(sm.extension_cutoff(MON, 24, 72), MON - timedelta(hours=72))


class StaleDealerMonitorTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ctx = override_settings(
            ADMIN_ONLY=ADMIN, ALERT_STATE_FILE=os.path.join(self.tmp.name, 'alerts.json'), ALERT_REMIND_HOURS=24,
            STALE_DEALER_HOURS=24, STALE_DEALER_WEEKEND_HOURS=72,
        )
        ctx.enable()
        self.addCleanup(ctx.disable)
        self.dealer = User.objects.create_user(
            email='dealer@example.com', password='x', dealership_name='Motoroo',
            is_active=True, is_approved=True, account_status='trial')
        GumtreeProfileListing.objects.create(user=self.dealer, profile_id='111')

    def _gumtree_run(self, hours_ago, outcome='success', at=WED):
        run = GumtreeSyncRun.objects.create(user=self.dealer, seller_profile_id='111', outcome=outcome, source='cron', fetched_count=5)
        GumtreeSyncRun.objects.filter(pk=run.pk).update(created_at=at - timedelta(hours=hours_ago))

    def _ext_report(self, hours_ago, at=WED, **kw):
        ExtensionSyncStatus.objects.update_or_create(user=self.dealer, defaults={'status': 'ok', **kw})
        ExtensionSyncStatus.objects.filter(user=self.dealer).update(synced_at=at - timedelta(hours=hours_ago))

    def _run(self, now=WED):
        with mock.patch.object(alerting, 'EmailMessage') as email_cls, mock.patch.object(alerting.timezone, 'now', return_value=now):
            email_cls.return_value.send.return_value = 1
            summary = sm.check_stale_dealers(now=now)
        return summary, email_cls

    def test_fresh_dealer_sends_nothing(self):
        self._gumtree_run(5); self._ext_report(2)
        summary, email = self._run()
        email.assert_not_called()
        self.assertEqual(summary['gumtree'][self.dealer.id], 'ok')
        self.assertEqual(summary['extension'][self.dealer.id], 'ok')

    def test_stale_gumtree_alerts_kaz_naming_the_dealer(self):
        self._gumtree_run(30); self._ext_report(2)
        summary, email = self._run()
        email.assert_called_once()
        kw = email.call_args.kwargs
        self.assertEqual(kw['to'], ADMIN)
        self.assertEqual(kw['subject'], '[ALERT] Gumtree ads not refreshed — Motoroo')
        self.assertIn(f"id {self.dealer.id}, dealer@example.com", kw['body'])
        self.assertIn('30 h ago', kw['body'])
        self.assertEqual(summary['gumtree'][self.dealer.id], 'sent')

    def test_failed_fetches_do_not_count_as_a_refresh(self):
        self._gumtree_run(30, outcome='success'); self._gumtree_run(2, outcome='failed'); self._ext_report(1)
        _, email = self._run()
        email.assert_called_once()
        self.assertIn('attempts are FAILING', email.call_args.kwargs['body'])

    def test_stale_extension_alerts_with_last_status(self):
        self._gumtree_run(3); self._ext_report(26, status='no_facebook', status_detail='c_user cookie missing', extension_version='1.2.60')
        summary, email = self._run()
        email.assert_called_once()
        kw = email.call_args.kwargs
        self.assertEqual(kw['subject'], '[ALERT] Extension not reporting — Motoroo')
        self.assertIn('no_facebook — c_user cookie missing', kw['body'])
        self.assertIn('1.2.60', kw['body'])
        self.assertEqual(summary['extension'][self.dealer.id], 'sent')

    def test_initial_then_suppressed_then_reminder_then_resolved(self):
        self._gumtree_run(3); self._ext_report(30)
        _, email = self._run()
        self.assertEqual(email.call_count, 1)                       # initial
        day2 = WED + timedelta(hours=23)
        self._gumtree_run(1, at=day2)                                # Gumtree keeps refreshing; only the extension is stale
        with mock.patch.object(alerting, 'EmailMessage') as e2, mock.patch.object(alerting.timezone, 'now', return_value=day2):
            e2.return_value.send.return_value = 1
            sm.check_stale_dealers(now=day2)
        e2.assert_not_called()                                       # still stale, < 24 h since sent → suppressed
        day3 = WED + timedelta(hours=25)
        self._gumtree_run(1, at=day3)
        with mock.patch.object(alerting, 'EmailMessage') as e3, mock.patch.object(alerting.timezone, 'now', return_value=day3):
            e3.return_value.send.return_value = 1
            sm.check_stale_dealers(now=day3)
        self.assertTrue(e3.call_args.kwargs['subject'].startswith('[STILL FAILING] Extension not reporting'))
        day4 = WED + timedelta(hours=30)                             # Friday afternoon Sydney (+48 h would be Saturday → skipped)
        self._gumtree_run(1, at=day4)
        self._ext_report(1, at=day4)                                 # extension is back
        with mock.patch.object(alerting, 'EmailMessage') as e4, mock.patch.object(alerting.timezone, 'now', return_value=day4):
            e4.return_value.send.return_value = 1
            sm.check_stale_dealers(now=day4)
        self.assertTrue(e4.call_args.kwargs['subject'].startswith('[RESOLVED] Extension not reporting'))
        self.assertEqual(alerting.open_alerts(), {})

    def test_weekend_is_skipped_entirely(self):
        self._gumtree_run(60, at=SAT); self._ext_report(60, at=SAT)
        summary, email = self._run(now=SAT)
        email.assert_not_called()
        self.assertFalse(summary['working_day'])
        self.assertEqual(summary['checked'], 0)

    def test_monday_does_not_flag_a_friday_extension_report(self):
        self._gumtree_run(3, at=MON)
        self._ext_report(60, at=MON)   # Friday evening Sydney
        _, email = self._run(now=MON)
        email.assert_not_called()
        self._ext_report(80, at=MON)   # Thursday → stale even over the weekend
        _, email = self._run(now=MON)
        email.assert_called_once()
        self.assertIn('Extension not reporting', email.call_args.kwargs['subject'])

    def test_dealer_who_never_reported_or_has_no_gumtree_profile_is_not_flagged(self):
        other = User.objects.create_user(email='new@example.com', password='x', is_active=True, is_approved=True, account_status='trial')
        self._gumtree_run(3); self._ext_report(1)
        summary, email = self._run()
        email.assert_not_called()
        self.assertNotIn(other.id, summary['gumtree'])
        self.assertNotIn(other.id, summary['extension'])

    def test_inactive_or_expired_dealers_are_ignored(self):
        self._gumtree_run(60); self._ext_report(60)
        for field, value in (('is_active', False), ('is_approved', False), ('account_status', 'trial_expired')):
            User.objects.filter(pk=self.dealer.pk).update(is_active=True, is_approved=True, account_status='trial')
            User.objects.filter(pk=self.dealer.pk).update(**{field: value})
            summary, email = self._run()
            email.assert_not_called()
            self.assertEqual(summary['checked'], 0, field)
