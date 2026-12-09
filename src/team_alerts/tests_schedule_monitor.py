"""Scheduled-task monitor: overdue detection from each task's own crontab + grace,
alert to ADMIN_AND_TEAM via the central sender, [RESOLVED] after the task runs again.

Run: python src/manage.py test team_alerts.tests_schedule_monitor
"""
import os
import tempfile
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from django_celery_beat.models import CrontabSchedule, IntervalSchedule, PeriodicTask
from django_celery_beat.tzcrontab import TzAwareCrontab

from team_alerts import alerting
from team_alerts import schedule_monitor as sm

TEAM = ['autorelister@gmail.com', 'team@example.com']

UTC = dt_timezone.utc
PERTH = 'Australia/Perth'          # UTC+8, no DST — what CELERY_TIMEZONE is set to


def utc(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


# "0 3,8" Australia/Perth — the schedule shared by the Gumtree and custom-domain
# checks, and the one that produced the false alerts. 03:00 and 08:00 Perth are
# 19:00 and 00:00 UTC, so the gaps are UNEVEN: 5 hours, then 19 hours.
PERTH_3_8_FIRES = [
    utc(2026, 12, 2, 19),   # 03:00 Perth, 3 Dec
    utc(2026, 12, 3, 0),    # 08:00 Perth, 3 Dec
    utc(2026, 12, 3, 19),   # 03:00 Perth, 4 Dec
    utc(2026, 12, 4, 0),    # 08:00 Perth, 4 Dec
    utc(2026, 12, 4, 19),   # 03:00 Perth, 5 Dec
]


class ScheduledTaskMonitorTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ctx = override_settings(
            ALERT_STATE_FILE=os.path.join(self.tmp.name, 'alerts.json'),
            ALERT_REMIND_HOURS=24,
            SCHEDULE_MONITOR_GRACE_MINUTES=120,
            SCHEDULE_MONITOR_TASK_NAMES=['Check_Trial_Expiry', 'Clean_30_days_Old_logs'],
            ADMIN_AND_TEAM=TEAM,
        )
        ctx.enable()
        self.addCleanup(ctx.disable)
        # Freeze the clock. These tests express "healthy" as "ran N hours ago",
        # which is only true for a DAILY schedule at some times of day: against a
        # real clock the suite passed or failed depending on the hour it ran
        # (a 00:05 task "last run 3 h ago" is genuinely overdue between 02:05 and
        # 03:05 local). 20:00 Perth is comfortably inside every fixture's window.
        self.now = utc(2026, 12, 3, 12)
        frozen = mock.patch('django.utils.timezone.now', side_effect=lambda: self.now)
        frozen.start()
        self.addCleanup(frozen.stop)
        # The post_migrate receiver in VehicleListing/apps.py creates the real Beat
        # rows while the test DB is built; clear them so these fixtures own the names.
        PeriodicTask.objects.all().delete()
        # timezone pinned, not left to CELERY_TIMEZONE: the production rows are
        # stored as Australia/Perth, while .env now says UTC, so the default would
        # make these tests depend on which of the two the environment happens to
        # have. The timezone IS the thing under test here.
        daily = CrontabSchedule.objects.create(minute='5', hour='0', timezone=PERTH)
        self.trial = PeriodicTask.objects.create(
            name='Check_Trial_Expiry', task='VehicleListing.tasks.check_trial_expiry_task', crontab=daily, enabled=True,
        )
        self.cleanup = PeriodicTask.objects.create(
            name='Clean_30_days_Old_logs', task='VehicleListing.tasks.cleanup_old_logs',
            crontab=CrontabSchedule.objects.create(minute='0', hour='1', timezone=PERTH), enabled=True,
        )

    def _set_last_run(self, pt, ago):
        PeriodicTask.objects.filter(pk=pt.pk).update(last_run_at=timezone.now() - ago)

    def _advance(self, **kw):
        """Move the frozen clock on — e.g. past ALERT_RESOLVE_GRACE_MINUTES."""
        self.now = self.now + timedelta(**kw)

    def _run(self, send_side_effect=None):
        with mock.patch.object(alerting, 'EmailMessage') as email_cls:
            email_cls.return_value.send.return_value = 1
            email_cls.return_value.send.side_effect = send_side_effect
            result = sm.scheduled_task_monitor()
        return result, email_cls

    def test_recent_runs_send_nothing(self):
        self._set_last_run(self.trial, timedelta(hours=3))
        self._set_last_run(self.cleanup, timedelta(hours=3))
        result, email = self._run()
        self.assertEqual(result, {'Check_Trial_Expiry': 'ok', 'Clean_30_days_Old_logs': 'ok'})
        email.assert_not_called()

    def test_daily_task_that_ran_on_time_14h_ago_is_not_overdue(self):
        # Regression: due used to be anchor + remaining_estimate(anchor), which
        # flagged a daily task overdue ~13 h after it ran exactly on schedule.
        now = timezone.now()
        ran = (now - timedelta(hours=14)).replace(second=30, microsecond=0)
        local = ran.astimezone(self.trial.crontab.timezone)
        cron = CrontabSchedule.objects.create(minute=str(local.minute), hour=str(local.hour),
                                              timezone=self.trial.crontab.timezone)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(crontab=cron, last_run_at=ran)
        self._set_last_run(self.cleanup, timedelta(hours=3))
        self.trial.refresh_from_db()
        due, anchor, _ = sm.expected_due_time(self.trial, now)
        self.assertEqual(anchor, ran)
        self.assertGreater(due, now)                                  # next run is tomorrow
        self.assertLess(due - ran, timedelta(hours=24, minutes=1))    # ...exactly one period later
        result, email = self._run()
        self.assertEqual(result['Check_Trial_Expiry'], 'ok')
        email.assert_not_called()

    def test_expected_due_time_is_the_next_crontab_fire_and_ignores_when_we_ask(self):
        """The due time is a property of the SCHEDULE and the LAST RUN only.

        Replaces an earlier test that asserted `due == now + remaining_estimate()`:
        that locked in the formula whose now-relative, timezone-blind answer
        caused the false alerts. The behaviour it was protecting — "a missed run
        puts the due time in the past" — is asserted below instead.
        """
        cron = CrontabSchedule.objects.create(minute='0', hour='1', timezone=PERTH)
        ran = utc(2026, 12, 2, 17)                       # 01:00 Perth, 3 Dec — on time
        PeriodicTask.objects.filter(pk=self.trial.pk).update(crontab=cron, last_run_at=ran)
        self.trial.refresh_from_db()
        expected = utc(2026, 12, 3, 17)                  # 01:00 Perth, 4 Dec

        # Same answer whenever the monitor happens to run.
        for now in (ran + timedelta(minutes=1), ran + timedelta(hours=7),
                    ran + timedelta(hours=23), ran + timedelta(days=3)):
            due, anchor, label = sm.expected_due_time(self.trial, now)
            self.assertEqual(due, expected, msg=f"due moved when asked at {now}")
            self.assertEqual((anchor, label), (ran, 'last run'))

        # A genuinely missed run therefore puts the due time in the PAST.
        self.assertLess(expected, utc(2026, 12, 4, 0))

    def test_crontab_due_time_never_consults_remaining_estimate(self):
        """Mechanism guard. remaining_estimate() measures from Celery's own clock
        and reads hour/minute off the datetime it is given WITHOUT converting it
        into the schedule's timezone — which is exactly how a Perth task came to
        look 16 hours overdue. A crontab must never reach it again."""
        cron = CrontabSchedule.objects.create(minute='0', hour='3,8', timezone=PERTH)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(
            crontab=cron, last_run_at=PERTH_3_8_FIRES[1])
        self.trial.refresh_from_db()
        with mock.patch.object(TzAwareCrontab, 'remaining_estimate') as est:
            due, _, _ = sm.expected_due_time(self.trial, utc(2026, 12, 3, 5))
        est.assert_not_called()
        self.assertEqual(due, PERTH_3_8_FIRES[2])

    # ── the production regression: Perth schedules, uneven gaps ──────────────

    def test_perth_twice_daily_task_running_on_time_is_never_overdue(self):
        """THE REGRESSION, swept across a whole day.

        "0 3,8" Australia/Perth fires at 19:00 and 00:00 UTC. The old
        calculation read the UTC hour of last_run_at (0) against the Perth cron
        hours (3, 8) and answered 03:00 UTC — 16 hours early — so each of the
        seven monitored tasks was flagged overdue for ~14 hours of every day
        while running exactly on schedule, emailing an [ALERT] and then a
        [RESOLVED] once a day.
        """
        cron = CrontabSchedule.objects.create(minute='0', hour='3,8', timezone=PERTH)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(crontab=cron)
        self.trial.refresh_from_db()
        grace = timedelta(minutes=120)

        start = utc(2026, 12, 3, 0)
        for step in range(0, 24 * 6):                     # every 10 min for 24 h
            now = start + timedelta(minutes=10 * step)
            ran = max(f for f in PERTH_3_8_FIRES if f <= now)      # ran on time
            next_fire = min(f for f in PERTH_3_8_FIRES if f > ran)
            PeriodicTask.objects.filter(pk=self.trial.pk).update(last_run_at=ran)
            self.trial.refresh_from_db()
            due, anchor, _ = sm.expected_due_time(self.trial, now)
            self.assertEqual(anchor, ran)
            self.assertEqual(due, next_fire, msg=f"wrong due time at {now}")
            self.assertLessEqual(now, due + grace,
                                 msg=f"FALSE overdue at {now} (ran {ran}, due {due})")

    def test_the_exact_alert_that_was_emailed_no_longer_fires(self):
        """2026-12-03: last run 00:00 UTC, monitor ran at 05:00 UTC, and the
        email said "Expected by: 02:59 UTC / Overdue by: 120 minutes". The real
        next run was 19:00 UTC — 14 hours away."""
        cron = CrontabSchedule.objects.create(minute='0', hour='3,8', timezone=PERTH)
        now = utc(2026, 12, 3, 5)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(
            crontab=cron, last_run_at=utc(2026, 12, 3, 0))
        PeriodicTask.objects.filter(pk=self.cleanup.pk).update(last_run_at=now - timedelta(minutes=30))
        self.trial.refresh_from_db()

        self.assertEqual(sm.expected_due_time(self.trial, now)[0], utc(2026, 12, 3, 19))
        with mock.patch.object(sm.timezone, 'now', return_value=now):
            result, email = self._run()
        self.assertEqual(result['Check_Trial_Expiry'], 'ok')
        email.assert_not_called()

    def test_genuine_miss_in_the_short_gap_still_alerts(self):
        """Do not suppress genuine alerts. The 03:00→08:00 Perth gap is 5 hours;
        a missed 08:00 Perth run must alert once the 2-hour grace expires."""
        cron = CrontabSchedule.objects.create(minute='0', hour='3,8', timezone=PERTH)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(
            crontab=cron, last_run_at=utc(2026, 12, 2, 19))   # 03:00 Perth; next due 00:00 UTC
        self.trial.refresh_from_db()

        # 01:59 UTC — one minute inside the grace: silent.
        now = utc(2026, 12, 3, 1, 59)
        PeriodicTask.objects.filter(pk=self.cleanup.pk).update(last_run_at=now - timedelta(minutes=30))
        with mock.patch.object(sm.timezone, 'now', return_value=now):
            result, email = self._run()
        self.assertEqual(result['Check_Trial_Expiry'], 'ok')
        email.assert_not_called()

        # 02:01 UTC — one minute past it: alert.
        now = utc(2026, 12, 3, 2, 1)
        PeriodicTask.objects.filter(pk=self.cleanup.pk).update(last_run_at=now - timedelta(minutes=30))
        with mock.patch.object(sm.timezone, 'now', return_value=now):
            result, email = self._run()
        self.assertEqual(result['Check_Trial_Expiry'], 'overdue 121m')
        email.assert_called_once()
        self.assertIn('Check_Trial_Expiry', email.call_args.kwargs['subject'])

    def test_genuine_miss_in_the_long_gap_still_alerts(self):
        """The 08:00→03:00 Perth gap is 19 hours. A missed 03:00 Perth run must
        alert — the fix must not turn a long gap into blanket silence."""
        cron = CrontabSchedule.objects.create(minute='0', hour='3,8', timezone=PERTH)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(
            crontab=cron, last_run_at=utc(2026, 12, 3, 0))     # next due 19:00 UTC
        self.trial.refresh_from_db()
        now = utc(2026, 12, 3, 21, 30)                          # 2.5 h past due
        PeriodicTask.objects.filter(pk=self.cleanup.pk).update(last_run_at=now - timedelta(minutes=30))
        with mock.patch.object(sm.timezone, 'now', return_value=now):
            result, email = self._run()
        self.assertEqual(result['Check_Trial_Expiry'], 'overdue 150m')
        email.assert_called_once()

    # ── timezone handling ───────────────────────────────────────────────────

    def test_each_schedule_is_evaluated_in_its_own_timezone(self):
        """The same crontab text in two timezones must give two different UTC
        due times. "0 8" is 08:00 UTC under UTC and 00:00 UTC under Perth."""
        ran = utc(2026, 12, 2, 12)
        for tz_name, expected in ((('UTC'), utc(2026, 12, 2, 20)),
                                  ((PERTH), utc(2026, 12, 3, 0))):
            cron = CrontabSchedule.objects.create(minute='0', hour='8,20', timezone=tz_name)
            PeriodicTask.objects.filter(pk=self.trial.pk).update(crontab=cron, last_run_at=ran)
            self.trial.refresh_from_db()
            self.assertEqual(sm.expected_due_time(self.trial, ran + timedelta(hours=1))[0],
                             expected, msg=f"timezone {tz_name} evaluated wrongly")

    def test_due_time_is_independent_of_the_timezone_the_anchor_arrives_in(self):
        """last_run_at reaches us as UTC from the ORM, but the same instant
        expressed in any other timezone must give the same answer — that
        conversion is what the old calculation was missing."""
        cron = CrontabSchedule.objects.create(minute='0', hour='3,8', timezone=PERTH)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(crontab=cron)
        self.trial.refresh_from_db()
        instant = utc(2026, 12, 3, 0)
        import zoneinfo
        for zone in ('UTC', 'Australia/Perth', 'America/New_York', 'Asia/Kolkata'):
            anchor = instant.astimezone(zoneinfo.ZoneInfo(zone))
            PeriodicTask.objects.filter(pk=self.trial.pk).update(last_run_at=anchor)
            self.trial.refresh_from_db()
            self.assertEqual(sm.expected_due_time(self.trial, utc(2026, 12, 3, 5))[0],
                             utc(2026, 12, 3, 19), msg=f"anchor in {zone} gave a different answer")

    def test_hourly_schedule_is_unaffected_by_timezone(self):
        """Sanity check on the diagnosis: a task whose hour field is "*" was
        never affected, because every hour matches whichever way it is read.
        That is why the monitor's own hourly schedule never alerted falsely."""
        for tz_name in ('UTC', PERTH):
            cron = CrontabSchedule.objects.create(minute='0', hour='*', timezone=tz_name)
            PeriodicTask.objects.filter(pk=self.trial.pk).update(
                crontab=cron, last_run_at=utc(2026, 12, 3, 5))
            self.trial.refresh_from_db()
            self.assertEqual(sm.expected_due_time(self.trial, utc(2026, 12, 3, 5, 30))[0],
                             utc(2026, 12, 3, 6), msg=f"hourly broke under {tz_name}")

    # ── other schedule shapes ───────────────────────────────────────────────

    def test_weekly_schedule_next_fire_is_a_week_later(self):
        cron = CrontabSchedule.objects.create(minute='0', hour='9', day_of_week='mon',
                                              timezone=PERTH)
        ran = utc(2026, 11, 30, 1)          # Monday 09:00 Perth, 30 Nov 2026
        PeriodicTask.objects.filter(pk=self.trial.pk).update(crontab=cron, last_run_at=ran)
        self.trial.refresh_from_db()
        self.assertEqual(sm.expected_due_time(self.trial, ran + timedelta(hours=3))[0],
                         utc(2026, 12, 7, 1))

    def test_monthly_schedule_next_fire_is_next_month(self):
        cron = CrontabSchedule.objects.create(minute='0', hour='4', day_of_month='1',
                                              timezone=PERTH)
        ran = utc(2026, 11, 30, 20)         # 04:00 Perth on 1 Dec
        PeriodicTask.objects.filter(pk=self.trial.pk).update(crontab=cron, last_run_at=ran)
        self.trial.refresh_from_db()
        self.assertEqual(sm.expected_due_time(self.trial, ran + timedelta(hours=3))[0],
                         utc(2026, 12, 31, 20))   # 04:00 Perth on 1 Jan

    def test_uneven_minute_schedule(self):
        """Uneven intervals within the hour: 07, 09 then 41 past."""
        cron = CrontabSchedule.objects.create(minute='7,9,41', hour='*', timezone=PERTH)
        for ran, expected in ((utc(2026, 12, 3, 5, 7), utc(2026, 12, 3, 5, 9)),
                              (utc(2026, 12, 3, 5, 9), utc(2026, 12, 3, 5, 41)),
                              (utc(2026, 12, 3, 5, 41), utc(2026, 12, 3, 6, 7))):
            PeriodicTask.objects.filter(pk=self.trial.pk).update(crontab=cron, last_run_at=ran)
            self.trial.refresh_from_db()
            self.assertEqual(sm.expected_due_time(self.trial, ran + timedelta(minutes=1))[0],
                             expected, msg=f"wrong next fire after {ran}")

    def test_interval_schedule_is_measured_from_the_last_run(self):
        """A PeriodicTask can carry an IntervalSchedule instead of a crontab
        (Django admin allows it). There is no crontab to walk, so the due time
        is one period after the last run."""
        every_30 = IntervalSchedule.objects.create(every=30, period=IntervalSchedule.MINUTES)
        ran = utc(2026, 12, 3, 5)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(
            crontab=None, interval=every_30, last_run_at=ran)
        self.trial.refresh_from_db()
        self.assertEqual(sm.expected_due_time(self.trial, ran + timedelta(minutes=5))[0],
                         ran + timedelta(minutes=30))

    def test_unwalkable_schedule_falls_back_to_celery_estimate(self):
        """Solar / clocked schedules have no crontab fields and no run_every;
        Celery's own estimate is then the only answer available."""
        now = timezone.now()
        pt = mock.Mock(last_run_at=now - timedelta(hours=14), date_changed=None)
        pt.name = 'Odd_Schedule'
        pt.schedule = mock.Mock(spec=['remaining_estimate'])
        pt.schedule.remaining_estimate.return_value = timedelta(hours=10)
        due, anchor, label = sm.expected_due_time(pt, now)
        pt.schedule.remaining_estimate.assert_called_once_with(pt.last_run_at)
        self.assertEqual((due, anchor, label), (now + timedelta(hours=10), pt.last_run_at, 'last run'))

    # ── the alert itself ────────────────────────────────────────────────────

    def test_alert_names_the_queue_the_task_actually_runs_on(self):
        """Three of the seven monitored tasks run on relister_queue. The alert
        used to tell the reader to check "the scheduling-queue worker" for all
        of them, which is the wrong worker for exactly the tasks that alerted."""
        # Celery's autodiscovery is lazy, so in a Django test process only the
        # task modules something has imported are in the registry. A worker has
        # them all; import them here so this asserts against the real @shared_task
        # queue= arguments rather than whatever happens to be loaded.
        import VehicleListing.tasks  # noqa: F401
        import payments.tasks        # noqa: F401

        self.assertEqual(sm.task_queue_name('VehicleListing.tasks.cleanup_old_logs'),
                         'relister_queue')
        self.assertEqual(sm.task_queue_name('VehicleListing.tasks.check_gumtree_profile_relisting_task'),
                         'relister_queue')
        self.assertEqual(sm.task_queue_name('payments.tasks.mark_overdue_invoices'),
                         'scheduling_queue')
        self.assertIsNone(sm.task_queue_name('no.such.task.exists'))

        self._set_last_run(self.trial, timedelta(hours=3))
        PeriodicTask.objects.filter(pk=self.cleanup.pk).update(last_run_at=timezone.now() - timedelta(days=2))
        _, email = self._run()
        body = email.call_args.kwargs['body']
        self.assertIn('Queue: relister_queue', body)
        self.assertIn('the relister_queue worker', body)
        self.assertNotIn('scheduling-queue', body)

    def test_alert_states_both_utc_and_the_schedules_local_time(self):
        """These alerts were dismissed as a glitch partly because they quoted an
        "Expected by" hour in UTC that matches no line of the Perth schedule
        printed two lines above it."""
        cron = CrontabSchedule.objects.create(minute='0', hour='3,8', timezone=PERTH)
        PeriodicTask.objects.filter(pk=self.trial.pk).update(
            crontab=cron, last_run_at=utc(2026, 12, 3, 0))
        now = utc(2026, 12, 3, 22)                       # genuinely 3 h past the 19:00 run
        PeriodicTask.objects.filter(pk=self.cleanup.pk).update(last_run_at=now - timedelta(minutes=30))
        with mock.patch.object(sm.timezone, 'now', return_value=now):
            _, email = self._run()
        body = email.call_args.kwargs['body']
        self.assertIn('Last run: 2026-12-03 00:00 UTC (08:00 Australia/Perth)', body)
        self.assertIn('Expected by: 2026-12-03 19:00 UTC (03:00 Australia/Perth)', body)

    def test_utc_str_converts_rather_than_relabelling(self):
        """The old body formatted the datetime as-is and appended the word
        "UTC"; a non-UTC datetime would have been mislabelled, not converted."""
        import zoneinfo
        perth_noon = datetime(2026, 12, 3, 12, 0, tzinfo=zoneinfo.ZoneInfo(PERTH))
        self.assertEqual(sm.utc_str(perth_noon), '2026-12-03 04:00 UTC')
        self.assertEqual(sm.local_suffix(perth_noon, zoneinfo.ZoneInfo(PERTH)),
                         ' (12:00 Australia/Perth)')
        self.assertEqual(sm.local_suffix(perth_noon, dt_timezone.utc), '')
        self.assertEqual(sm.local_suffix(perth_noon, None), '')

    def test_task_missed_by_more_than_grace_alerts_team_once(self):
        # Last ran 2 days ago → the next daily run was due ~1 day ago, well past 2h grace.
        self._set_last_run(self.trial, timedelta(days=2))
        self._set_last_run(self.cleanup, timedelta(hours=3))
        result, email = self._run()
        self.assertTrue(result['Check_Trial_Expiry'].startswith('overdue'))
        email.assert_called_once()
        kwargs = email.call_args.kwargs
        self.assertEqual(kwargs['to'], TEAM)
        self.assertIn('Check_Trial_Expiry', kwargs['subject'])
        self.assertNotIn('Clean_30_days_Old_logs', kwargs['subject'])
        email.return_value.send.assert_called_once_with(fail_silently=False)
        _, email2 = self._run()  # still overdue → no repeat
        email2.assert_not_called()

    def test_within_grace_is_not_overdue(self):
        due_anchor = timezone.now() - timedelta(hours=1)
        with mock.patch.object(sm, 'expected_due_time', return_value=(due_anchor, due_anchor - timedelta(days=1), 'last run')):
            self._set_last_run(self.trial, timedelta(days=1, hours=1))
            self._set_last_run(self.cleanup, timedelta(hours=3))
            _, email = self._run()
        email.assert_not_called()

    def test_recovery_resolves_and_overdue_again_alerts_again(self):
        self._set_last_run(self.trial, timedelta(days=2))
        self._set_last_run(self.cleanup, timedelta(hours=3))
        self._run()  # alert 1
        # The clock has to move past ALERT_RESOLVE_GRACE_MINUTES (10) before a
        # [RESOLVED] is sent — resolve_alert defers it while the issue was raised
        # that recently, so a check flapping between runs does not email twice a
        # run. Without this the test asserted a [RESOLVED] that alerting.py is
        # designed not to send yet, and it failed on master for that reason.
        self._advance(minutes=20)
        self._set_last_run(self.trial, timedelta(hours=2))  # task ran again → recovered
        _, email = self._run()
        email.assert_called_once()
        self.assertTrue(email.call_args.kwargs['subject'].startswith('[RESOLVED]'))
        self._advance(minutes=20)
        self._set_last_run(self.trial, timedelta(days=3))  # overdue again
        _, email = self._run()
        email.assert_called_once()
        self.assertTrue(email.call_args.kwargs['subject'].startswith('[ALERT]'))

    def test_never_run_task_measured_from_date_changed(self):
        PeriodicTask.objects.filter(pk=self.trial.pk).update(last_run_at=None, date_changed=timezone.now() - timedelta(days=2))
        self._set_last_run(self.cleanup, timedelta(hours=3))
        result, email = self._run()
        self.assertTrue(result['Check_Trial_Expiry'].startswith('overdue'))
        email.assert_called_once()
        self.assertIn('Enabled/changed', email.call_args.kwargs['body'])

    def test_disabled_task_is_ignored(self):
        PeriodicTask.objects.filter(pk=self.trial.pk).update(enabled=False, last_run_at=timezone.now() - timedelta(days=10))
        self._set_last_run(self.cleanup, timedelta(hours=3))
        result, email = self._run()
        self.assertEqual(result['Check_Trial_Expiry'], 'disabled')
        email.assert_not_called()

    def test_failed_send_is_retried_next_run(self):
        self._set_last_run(self.trial, timedelta(days=2))
        self._set_last_run(self.cleanup, timedelta(hours=3))
        self._run(send_side_effect=Exception('flashpost 500'))
        _, email = self._run()
        email.assert_called_once()
