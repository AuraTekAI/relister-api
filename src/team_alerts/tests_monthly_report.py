"""Monthly reliability report (Beat task monthly_report_of_relister): the
period is always the PREVIOUS calendar month, the figures come from the tables
that already exist, an 'empty' Gumtree check is never counted as a success, and
one HTML+text email goes to ADMIN_ONLY.

Run: python src/manage.py test team_alerts.tests_monthly_report
"""
import os
import tempfile
from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest import mock

from django.test import TestCase, override_settings

from accounts.models import User
from extension_logs.models import DailyActiveUser
from team_alerts import alerting
from team_alerts import monthly_report as mr
from team_alerts.models import FailureEvent, TeamAlertLog
from VehicleListing.models import ExtensionSyncStatus, GumtreeSyncRun, VehicleListing

ADMIN = ['autorelister@gmail.com']
# Perth is UTC+8 with no DST. 2026-12-01 00:00 Perth == 2026-11-30 16:00 UTC.
NOV_START = datetime(2026, 10, 31, 16, 0, tzinfo=dt_timezone.utc)
NOV_MID = datetime(2026, 11, 15, 2, 0, tzinfo=dt_timezone.utc)
NOV_END = datetime(2026, 11, 30, 16, 0, tzinfo=dt_timezone.utc)
OCT_MID = datetime(2026, 10, 15, 2, 0, tzinfo=dt_timezone.utc)


class PeriodTests(TestCase):
    def test_first_of_month_reports_the_previous_month(self):
        start, end, label = mr.previous_month_range(date(2026, 12, 1))
        self.assertEqual(label, 'November 2026')
        self.assertEqual(start, NOV_START)
        self.assertEqual(end, NOV_END)

    def test_january_rolls_back_into_december(self):
        _, _, label = mr.previous_month_range(date(2027, 1, 1))
        self.assertEqual(label, 'December 2026')

    def test_period_is_half_open_so_months_never_overlap(self):
        _, nov_end, _ = mr.previous_month_range(date(2026, 12, 1))
        dec_start, _, _ = mr.previous_month_range(date(2027, 1, 1))
        self.assertEqual(nov_end, dec_start)

    def test_pct_handles_a_month_with_no_checks(self):
        self.assertIsNone(mr._pct(0, 0))
        self.assertEqual(mr._pct(3, 4), 75.0)


class DealerFiguresTests(TestCase):
    def setUp(self):
        self.dealer = User.objects.create_user(
            email='dealer@example.com', password='x', dealership_name='Motoroo',
            is_active=True, is_approved=True, account_status='active')
        self.start, self.end, self.label = mr.previous_month_range(date(2026, 12, 1))

    def _listing(self, created, **kw):
        row = VehicleListing.objects.create(user=self.dealer, **kw)
        VehicleListing.objects.filter(pk=row.pk).update(created_at=created, updated_at=created)
        return row

    def _run(self, at, outcome='success', count=5, **kw):
        row = GumtreeSyncRun.objects.create(
            user=self.dealer, seller_profile_id='111', outcome=outcome,
            source='cron', fetched_count=count, **kw)
        GumtreeSyncRun.objects.filter(pk=row.pk).update(created_at=at)
        return row

    def _report(self):
        return mr.dealer_report(self.dealer, self.start, self.end)

    def test_only_the_reported_month_is_counted(self):
        self._listing(NOV_MID)
        self._listing(OCT_MID)          # previous month — must not count as new
        r = self._report()
        self.assertEqual(r['listings']['total'], 2)
        self.assertEqual(r['listings']['new'], 1)

    def test_empty_checks_are_not_counted_as_successful(self):
        self._run(NOV_MID, 'success', 70)
        self._run(NOV_MID + timedelta(days=1), 'empty', 0)
        self._run(NOV_MID + timedelta(days=2), 'empty', 0)
        g = self._report()['gumtree']
        self.assertEqual(g['success'], 1)
        self.assertEqual(g['zero_ad_days'], 2)
        self.assertEqual(g['checks'], 3)

    def test_failed_checks_report_their_error(self):
        self._run(NOV_MID, 'failed', 0, http_status=422, error_detail='RESP001 could not get content')
        g = self._report()['gumtree']
        self.assertEqual(g['failed'], 1)
        self.assertEqual(g['errors'][0][0], 422)
        self.assertIn('RESP001', g['errors'][0][1])

    def test_reliability_counts_answered_checks_not_useful_ones(self):
        self._run(NOV_MID, 'success', 70)
        self._run(NOV_MID + timedelta(days=1), 'empty', 0)
        self._run(NOV_MID + timedelta(days=2), 'failed', 0)
        # 2 of 3 answered; the empty one is still visible in zero_ad_days.
        self.assertEqual(self._report()['gumtree']['reliability_pct'], 66.7)

    def test_deliveries_come_from_the_daily_activity_rows(self):
        DailyActiveUser.objects.create(
            user=self.dealer, date=date(2026, 11, 10), active=True,
            listed_count=4, relisted_count=2, deleted_count=1)
        DailyActiveUser.objects.create(
            user=self.dealer, date=date(2026, 10, 10), active=True, listed_count=99)
        d = self._report()['deliveries']
        self.assertEqual(d['published'], 4)
        self.assertEqual(d['relisted'], 2)
        self.assertEqual(d['total'], 6)      # October's 99 excluded
        self.assertEqual(d['active_days'], 1)

    def test_sold_counts_the_month_it_sold_not_the_month_it_was_created(self):
        row = self._listing(OCT_MID, status='sold')
        VehicleListing.objects.filter(pk=row.pk).update(sold_at=NOV_MID)
        self.assertEqual(self._report()['listings']['sold'], 1)

    def test_problem_counts_are_split_by_kind(self):
        FailureEvent.objects.create(user=self.dealer, kind='publish', occurred_at=NOV_MID)
        FailureEvent.objects.create(user=self.dealer, kind='publish', occurred_at=NOV_MID)
        FailureEvent.objects.create(user=self.dealer, kind='delete', occurred_at=NOV_MID)
        FailureEvent.objects.create(user=self.dealer, kind='publish', occurred_at=OCT_MID)
        TeamAlertLog.objects.create(
            user=self.dealer, alert_type='gumtree_listing_drop', active_listings=0, inactive_listings=70)
        TeamAlertLog.objects.filter(user=self.dealer).update(sent_at=NOV_MID)
        p = self._report()['problems']
        self.assertEqual(p['publish_failed'], 2)
        self.assertEqual(p['delete_failed'], 1)
        self.assertEqual(p['alerts_sent'], 1)

    def test_facebook_figures_come_from_the_sync_status(self):
        ExtensionSyncStatus.objects.create(
            user=self.dealer, status='ok', fb_count=68, unpublished_count=2, extension_version='1.2.61')
        fb = self._report()['facebook']
        self.assertEqual(fb['live'], 68)
        self.assertEqual(fb['version'], '1.2.61')

    def test_a_dealer_with_no_data_reports_zeroes_not_an_error(self):
        r = self._report()
        self.assertEqual(r['listings']['total'], 0)
        self.assertEqual(r['gumtree']['checks'], 0)
        self.assertIsNone(r['gumtree']['reliability_pct'])


class ReportAndEmailTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ctx = override_settings(
            ADMIN_ONLY=ADMIN, ALERT_STATE_FILE=os.path.join(self.tmp.name, 'alerts.json'))
        ctx.enable()
        self.addCleanup(ctx.disable)
        self.dealer = User.objects.create_user(
            email='dealer@example.com', password='x', dealership_name='Motoroo',
            is_active=True, is_approved=True, account_status='active')
        self.start, self.end, self.label = mr.previous_month_range(date(2026, 12, 1))

    def _run(self, outcome, count=0, at=NOV_MID):
        row = GumtreeSyncRun.objects.create(
            user=self.dealer, seller_profile_id='111', outcome=outcome,
            source='cron', fetched_count=count)
        GumtreeSyncRun.objects.filter(pk=row.pk).update(created_at=at)

    def test_inactive_dealers_are_left_out(self):
        User.objects.create_user(
            email='cancelled@example.com', password='x', dealership_name='Gone',
            is_active=True, is_approved=True, account_status='cancelled')
        report = mr.build_report(self.start, self.end, self.label)
        self.assertEqual([d['dealer'] for d in report['dealers']], ['Motoroo'])

    def test_a_month_of_only_empty_checks_is_flagged_for_attention(self):
        self._run('empty'); self._run('empty', at=NOV_MID + timedelta(days=1))
        report = mr.build_report(self.start, self.end, self.label)
        self.assertEqual(report['system']['silent_zero_dealers'], ['Motoroo'])
        self.assertIn('Motoroo', report['system']['silent_zero_dealers'])

    def test_a_dealer_with_real_ads_is_not_flagged(self):
        self._run('success', 70); self._run('empty', at=NOV_MID + timedelta(days=1))
        report = mr.build_report(self.start, self.end, self.label)
        self.assertEqual(report['system']['silent_zero_dealers'], [])

    def test_one_failing_dealer_does_not_lose_the_whole_report(self):
        User.objects.create_user(
            email='other@example.com', password='x', dealership_name='Second',
            is_active=True, is_approved=True, account_status='active')
        real = mr.dealer_report

        def explode(user, start, end):
            if user.email == 'dealer@example.com':
                raise ValueError('boom')
            return real(user, start, end)

        with mock.patch.object(mr, 'dealer_report', side_effect=explode):
            report = mr.build_report(self.start, self.end, self.label)
        self.assertEqual([d['dealer'] for d in report['dealers']], ['Second'])

    def test_both_renderings_contain_the_period_and_the_dealer(self):
        self._run('success', 70)
        report = mr.build_report(self.start, self.end, self.label)
        text, html = mr.render_text(report), mr.render_html(report)
        for body in (text, html):
            self.assertIn('November 2026', body)
            self.assertIn('Motoroo', body)
        self.assertTrue(html.lstrip().startswith('<!DOCTYPE html>'))
        self.assertIn('price history', text)   # the stated limitation is never dropped

    def test_html_escapes_a_dealer_name_that_contains_markup(self):
        self.dealer.dealership_name = 'A & B <script>'
        self.dealer.save()
        report = mr.build_report(self.start, self.end, self.label)
        html = mr.render_html(report)
        self.assertNotIn('<script>', html)
        self.assertIn('&amp;', html)

    def test_task_sends_one_html_email_to_admin_only(self):
        self._run('success', 70)
        with mock.patch.object(alerting, 'EmailMultiAlternatives') as cls:
            cls.return_value.send.return_value = 1
            result = mr.monthly_report_of_relister(today=date(2026, 12, 1))
        self.assertTrue(result['sent'])
        self.assertEqual(result['period'], 'November 2026')
        self.assertEqual(cls.call_args.kwargs['to'], ADMIN)
        self.assertIn('November 2026', cls.call_args.kwargs['subject'])
        # the HTML goes on as an alternative, the plain text stays the body
        self.assertEqual(cls.return_value.attach_alternative.call_args[0][1], 'text/html')

    def test_task_never_raises_when_the_report_cannot_be_built(self):
        with mock.patch.object(mr, 'build_report', side_effect=RuntimeError('db down')):
            result = mr.monthly_report_of_relister(today=date(2026, 12, 1))
        self.assertFalse(result['sent'])
        self.assertIn('db down', result['error'])


class HtmlLayoutTests(TestCase):
    """The HTML must survive real email clients: inline styles only (Gmail and
    Outlook strip <style>), and under the clipping limit at any dealer count."""

    def _dealer(self, i, outcome, count):
        u = User.objects.create_user(
            email=f'd{i}@example.com', password='x', dealership_name=f'Dealer Number {i}',
            is_active=True, is_approved=True, account_status='active')
        row = GumtreeSyncRun.objects.create(
            user=u, seller_profile_id='1', outcome=outcome, source='cron', fetched_count=count)
        GumtreeSyncRun.objects.filter(pk=row.pk).update(created_at=NOV_MID)
        return u

    def _html(self):
        start, end, label = mr.previous_month_range(date(2026, 12, 1))
        return mr.render_html(mr.build_report(start, end, label))

    def test_no_style_block_every_rule_is_inline(self):
        self._dealer(0, 'success', 70)
        html = self._html()
        self.assertNotIn('<style', html)
        self.assertIn('style="font-family', html.replace("style='font-family", 'style="font-family'))

    def test_healthy_dealers_get_no_detail_card_only_a_summary_line(self):
        self._dealer(0, 'success', 70)
        html = self._html()
        self.assertIn('clean month', html)

    def test_a_flagged_dealer_gets_a_card_with_its_status(self):
        self._dealer(0, 'empty', 0)
        html = self._html()
        self.assertIn('No ads all month', html)
        self.assertIn('Needs attention', html)

    def test_stays_under_the_clipping_limit_when_every_dealer_is_flagged(self):
        for i in range(60):
            self._dealer(i, 'empty', 0)
        html = self._html()
        self.assertLess(len(html), 102 * 1024, 'Gmail would clip this email')
        self.assertIn('not shown', html)   # the omission is declared, never silent

    def test_the_byte_budget_always_keeps_at_least_one_card(self):
        self._dealer(0, 'empty', 0)
        with override_settings(MONTHLY_REPORT_MAX_BYTES=1):
            html = self._html()
        self.assertIn('Dealer Number 0', html)


class FlashpostHtmlPayloadTests(TestCase):
    """The Flashpost backend builds its own payload and used to read only
    `content_subtype`, so an EmailMultiAlternatives HTML part was dropped and
    the recipient saw plain text only. Each branch is pinned here."""

    def _payload(self, msg):
        from relister.email_backend import FlashpostEmailBackend
        return FlashpostEmailBackend(fail_silently=True)._build_payload(msg)

    def test_html_alternative_is_sent_as_html_and_text_is_kept(self):
        from django.core.mail import EmailMultiAlternatives
        msg = EmailMultiAlternatives(
            subject='s', body='plain version', from_email='a@x.com', to=['b@x.com'])
        msg.attach_alternative('<h1>pretty</h1>', 'text/html')
        payload = self._payload(msg)
        self.assertEqual(payload['html_body'], '<h1>pretty</h1>')
        self.assertEqual(payload['text_body'], 'plain version')

    def test_a_non_html_alternative_is_ignored(self):
        from django.core.mail import EmailMultiAlternatives
        msg = EmailMultiAlternatives(subject='s', body='plain', from_email='a@x.com', to=['b@x.com'])
        msg.attach_alternative('a,b,c', 'text/csv')
        payload = self._payload(msg)
        self.assertNotIn('html_body', payload)
        self.assertEqual(payload['text_body'], 'plain')

    def test_plain_email_is_unchanged(self):
        from django.core.mail import EmailMessage
        payload = self._payload(
            EmailMessage(subject='s', body='just text', from_email='a@x.com', to=['b@x.com']))
        self.assertNotIn('html_body', payload)
        self.assertEqual(payload['text_body'], 'just text')

    def test_content_subtype_html_still_works(self):
        from django.core.mail import EmailMessage
        msg = EmailMessage(subject='s', body='<b>x</b>', from_email='a@x.com', to=['b@x.com'])
        msg.content_subtype = 'html'
        payload = self._payload(msg)
        self.assertEqual(payload['html_body'], '<b>x</b>')
        self.assertIn('x', payload['text_body'])

    def test_the_real_report_email_carries_html(self):
        """End to end: the task's message reaches the backend with HTML intact."""
        from django.core import mail
        User.objects.create_user(
            email='d2@example.com', password='x', dealership_name='Motoroo',
            is_active=True, is_approved=True, account_status='active')
        with override_settings(
                EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', ADMIN_ONLY=ADMIN):
            mr.monthly_report_of_relister(today=date(2026, 12, 1))
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        html = dict((m, c) for c, m in sent.alternatives)['text/html']
        payload = self._payload(sent)
        self.assertIn('<!DOCTYPE html>', html)
        self.assertEqual(payload['html_body'], html)
        self.assertIn('Motoroo', payload['html_body'])
