"""Scheduled Gumtree check: retries (straight away → ~15 min → ~1 h), the extra
check before the next scheduled run, the ~25-minute random spread between
dealers, the exact rejection text on the sync-run row, and the optional
stronger ZenRows setting.

Run: python src/manage.py test VehicleListing.tests_gumtree_retry --settings=relister.settings_test
"""
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from VehicleListing import gumtree_scraper, tasks
from VehicleListing.models import GumtreeProfileListing, GumtreeSyncRun


class _Resp:
    def __init__(self, status_code, payload=None, text=''):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


def _client(count_resp, full_resp=None, calls=None):
    client = mock.MagicMock()

    def _get(url, headers=None, params=None):
        if calls is not None:
            calls.append(params)
        return count_resp if 'size=1' in url else full_resp
    client.get.side_effect = _get
    return client


@override_settings(GUMTREE_FETCH_RETRY_DELAYS_MINUTES=['15', '60'], GUMTREE_FETCH_EXTRA_CHECK_MINUTES=120,
                   GUMTREE_CHECK_SPREAD_MINUTES=0, GUMTREE_ZENROWS_PARAMS='')
class GumtreeRetryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email='dealer@example.com', password='x', is_approved=True, is_active=True)
        self.profile = GumtreeProfileListing.objects.create(
            user=self.user, url='https://www.gumtree.com.au/sellerprofile/555', profile_id='555', status='pending')
        sleep = mock.patch.object(tasks.time, 'sleep')
        sleep.start()
        self.addCleanup(sleep.stop)
        self.queued = mock.patch.object(tasks.retry_gumtree_profile_check, 'apply_async')
        self.apply_async = self.queued.start()
        self.addCleanup(self.queued.stop)
        monitor = mock.patch('team_alerts.gumtree_listing_monitor.monitor_gumtree_listing_counts', return_value={})
        self.monitor = monitor.start()
        self.addCleanup(monitor.stop)

    def _fetch(self, outcome):
        """Patch get_gumtree_listings to record a run with this outcome."""
        def fake(url, user, source='cron'):
            ok = outcome == 'success'
            GumtreeSyncRun.objects.create(user=user, seller_profile_id='555', outcome=outcome, source=source,
                                          fetched_count=3 if ok else 0, returned_list_ids=['a', 'b', 'c'] if ok else [])
            return ok, outcome
        return mock.patch.object(tasks, 'get_gumtree_listings', side_effect=fake)

    def _queued(self):
        return [(c.kwargs['args'][1], c.kwargs['countdown']) for c in self.apply_async.call_args_list]

    # ── scheduled run ───────────────────────────────────────────────────────
    def test_failed_fetch_queues_retry_1_after_15_minutes(self):
        with self._fetch('failed'):
            tasks.check_gumtree_profile_relisting_task()
        self.assertEqual(self._queued(), [(1, 15 * 60)])
        self.assertEqual(self.apply_async.call_args.kwargs['args'][0], self.profile.id)

    def test_successful_or_empty_fetch_is_not_retried(self):
        for outcome in ('success', 'empty'):
            with self._fetch(outcome):
                tasks.check_gumtree_profile_relisting_task()
        self.apply_async.assert_not_called()

    def test_unapproved_dealer_is_skipped_entirely(self):
        self.user.is_approved = False
        self.user.save(update_fields=['is_approved'])
        with self._fetch('failed') as fetch:
            tasks.check_gumtree_profile_relisting_task()
        fetch.assert_not_called()
        self.apply_async.assert_not_called()

    # ── retry chain ─────────────────────────────────────────────────────────
    def test_retry_chain_15m_then_1h_then_extra_check_then_stop(self):
        with self._fetch('failed'):
            r1 = tasks.retry_gumtree_profile_check(self.profile.id, 1)
            r2 = tasks.retry_gumtree_profile_check(self.profile.id, 2)
            r3 = tasks.retry_gumtree_profile_check(self.profile.id, 3)
        self.assertEqual((r1['status'], r1['next_in_minutes']), ('failed', 60))
        self.assertEqual((r2['status'], r2['next_in_minutes']), ('failed', 120))   # extra check
        self.assertEqual((r3['status'], r3['next_in_minutes']), ('failed', None))  # all retries used
        self.assertEqual(self._queued(), [(2, 60 * 60), (3, 120 * 60)])
        # Every attempt is on the audit log and was handed to the monitor (alert after all retries).
        self.assertEqual(GumtreeSyncRun.objects.filter(user=self.user, outcome='failed').count(), 3)
        self.assertEqual(self.monitor.call_count, 3)

    def test_retry_that_succeeds_ends_the_chain(self):
        with self._fetch('success'):
            r = tasks.retry_gumtree_profile_check(self.profile.id, 1)
        self.assertEqual((r['status'], r['next_in_minutes']), ('ok', None))
        self.apply_async.assert_not_called()
        self.monitor.assert_called_once()

    @override_settings(GUMTREE_FETCH_EXTRA_CHECK_MINUTES=0)
    def test_extra_check_can_be_disabled(self):
        with self._fetch('failed'):
            r = tasks.retry_gumtree_profile_check(self.profile.id, 2)
        self.assertIsNone(r['next_in_minutes'])
        self.apply_async.assert_not_called()

    def test_retry_for_a_deleted_profile_is_skipped(self):
        r = tasks.retry_gumtree_profile_check(self.profile.id + 999, 1)
        self.assertEqual(r['status'], 'skipped')

    # ── spread ──────────────────────────────────────────────────────────────
    @override_settings(GUMTREE_CHECK_SPREAD_MINUTES=25)
    def test_dealers_are_spread_over_about_25_minutes_with_random_gaps(self):
        gaps = [tasks._gumtree_gap_seconds(10) for _ in range(200)]
        self.assertTrue(all(75 <= g <= 225 for g in gaps), (min(gaps), max(gaps)))  # 150 s ± 50 %
        self.assertGreater(len(set(round(g) for g in gaps)), 20)  # actually random
        total = sum(tasks._gumtree_gap_seconds(10) for _ in range(10))
        self.assertTrue(15 * 60 <= total <= 35 * 60, total)

    @override_settings(GUMTREE_CHECK_SPREAD_MINUTES=0, SIMPLE_DELAY_START_TIME=1, SIMPLE_DELAY_END_TIME=3)
    def test_spread_zero_keeps_the_old_short_gaps(self):
        self.assertTrue(all(1 <= tasks._gumtree_gap_seconds(10) <= 3 for _ in range(50)))

    # ── exact rejection error + stronger scraper setting ────────────────────
    @mock.patch.object(gumtree_scraper, 'ZenRowsClient')
    def test_rejection_body_is_saved_on_the_sync_run(self, MockClient):
        MockClient.return_value = _client(_Resp(422, text='{"code":"RESP001","title":"Could not get content. Try premium proxy."}'))
        ok, _ = gumtree_scraper.get_gumtree_listings(self.profile.url, self.user)
        self.assertFalse(ok)
        run = GumtreeSyncRun.objects.get(user=self.user)
        self.assertEqual(run.http_status, 422)
        self.assertIn('count request HTTP 422: {"code":"RESP001"', run.error_detail)
        self.assertIn('Try premium proxy', run.error_detail)

    @mock.patch.object(gumtree_scraper, 'ZenRowsClient')
    def test_no_extra_params_by_default(self, MockClient):
        calls = []
        MockClient.return_value = _client(_Resp(200, {'totalCount': 0}), calls=calls)
        gumtree_scraper.get_gumtree_listings(self.profile.url, self.user)
        self.assertEqual(calls, [None])

    @override_settings(GUMTREE_ZENROWS_PARAMS='premium_proxy=true, proxy_country=au')
    @mock.patch.object(gumtree_scraper, 'ZenRowsClient')
    def test_stronger_scraper_setting_is_passed_to_zenrows(self, MockClient):
        calls = []
        MockClient.return_value = _client(_Resp(200, {'totalCount': 0}), calls=calls)
        gumtree_scraper.get_gumtree_listings(self.profile.url, self.user)
        self.assertEqual(calls, [{'premium_proxy': 'true', 'proxy_country': 'au'}])
