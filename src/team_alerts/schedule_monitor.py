"""
Scheduled-task monitoring — replaces the dropped Celery queue-backlog alert.

Every SCHEDULE_MONITOR_INTERVAL_MINUTES (Beat task "Scheduled_Task_Monitor")
this looks at the enabled django-celery-beat PeriodicTask rows listed in
SCHEDULE_MONITOR_TASK_NAMES (Gumtree check, custom-domain check, trial expiry,
renewal warnings, overdue invoices, overage report, log cleanup) and asks: has
each one run when its schedule said it should?

For each task the expected next run is derived from the task's OWN crontab,
walked in the SCHEDULE'S OWN TIMEZONE (see next_fire_after):
    due = first time the crontab fires strictly after last_run_at
(or after date_changed when it has never run). If now > due + grace period
(SCHEDULE_MONITOR_GRACE_MINUTES) the task is OVERDUE.

WHY NOT celery's remaining_estimate() — this was the cause of a run of false
"did not run" emails, two per affected task per day:

    due = now + schedule.remaining_estimate(last_run_at)

remaining_estimate() reads the hour/minute fields straight off the datetime it
is handed, WITHOUT first converting it into the schedule's timezone — that
conversion is django_celery_beat's job and it does it in TzAwareCrontab.is_due
(`last_run_at.astimezone(self.tz)`), which this monitor never went through. So
a last_run_at of 00:00 UTC was read as hour 0 and matched against a crontab
whose hours (3, 8) are Australia/Perth, putting the due time 16 hours early:
every Perth-scheduled task looked overdue for ~14 h a day, alerted once the
2-hour grace expired, and then [RESOLVED] itself when the real run landed.
None of the 7 monitored tasks passes a timezone when its CrontabSchedule row is
created (VehicleListing/apps.py), so each row carries whatever CELERY_TIMEZONE
was at the time; in production they are all Australia/Perth, so all 7 were
affected. Only a schedule whose hour field is "*" escaped, every hour matching
either way — which is why the monitor's own hourly row never alerted falsely.

Alerts go to KAZ_AND_TEAM through team_alerts.alerting: one email when a task
Alerts go to ADMIN_AND_TEAM through team_alerts.alerting: one email when a task
first becomes overdue, a reminder after ALERT_REMIND_HOURS if it is still
overdue, and a [RESOLVED] email once it has run again.

Limitations:
  * This runs under Beat too. If Beat itself is dead nothing runs, including
    this monitor — the DB/Redis and host checks cover the server side.
  * last_run_at is stamped by Beat when it SENDS the task, not when the task
    finishes. So this detects "was never dispatched" (dead Beat, missing
    worker, disabled row), not "ran and crashed" — Failure_Spike_Monitor and
    the per-task logs cover that.
"""
import logging
from datetime import datetime, timedelta, timezone as dt_timezone

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .alerting import raise_alert, resolve_alert

logger = logging.getLogger('relister_views')

DEFAULT_TASK_NAMES = [
    'Check_Gumtree_Profile_Re-Listings',
    'Check_Custom_Domain_Profile_Re-Listings',
    'Check_Trial_Expiry',
    'Check_Subscription_Renewal_Warnings',
    'Mark_Overdue_Invoices',
    'Report_Listing_Overage_Usage',
    'Clean_30_days_Old_logs',
]


# A crontab may legitimately have a gap of months ("0 4 1 1 *" = 1 January), so
# the walk below has to be allowed to run past a year before giving up.
MAX_SEARCH_DAYS = 400


def _setting(name, default):
    return getattr(settings, name, default)


def _localize(naive, tz):
    """Attach `tz` to a naive LOCAL datetime. django-celery-beat hands us a
    zoneinfo object (replace), but pytz is still possible under
    USE_DEPRECATED_PYTZ and needs localize()."""
    if hasattr(tz, 'localize'):
        return tz.localize(naive)
    return naive.replace(tzinfo=tz)


def utc_str(dt):
    """'2026-12-03 19:00 UTC' — always converted, never just relabelled."""
    return dt.astimezone(dt_timezone.utc).strftime('%Y-%m-%d %H:%M UTC')


def local_suffix(dt, tz):
    """' (03:00 Australia/Perth)'. The crontabs are written in local time, so an
    alert quoting only UTC names an hour that matches no line of the schedule it
    prints two lines above — which is how these alerts came to be read as a
    monitoring glitch rather than checked."""
    if tz is None or str(tz) == 'UTC':
        return ''
    return f" ({dt.astimezone(tz).strftime('%H:%M')} {tz})"


def next_fire_after(schedule, anchor):
    """
    The first time `schedule` fires STRICTLY AFTER `anchor`, as an aware UTC
    datetime — or None when `schedule` is not a crontab we can walk.

    The walk happens in the schedule's OWN timezone, so "3am Perth" stays 3am
    Perth whatever timezone `anchor` arrives in, and the answer does not depend
    on when the monitor happens to run. That is the whole fix; see the module
    docstring for what remaining_estimate() did instead.

    Uneven gaps fall out for free: "0 3,8" Australia/Perth fires 5 hours apart
    and then 19 hours apart, and each run's next fire is computed from that
    run rather than from an assumed average period.
    """
    minutes = getattr(schedule, 'minute', None)
    hours = getattr(schedule, 'hour', None)
    if not minutes or not hours:
        return None  # interval / solar / clocked — not a crontab

    tz = getattr(schedule, 'tz', None) or dt_timezone.utc
    days_of_month = schedule.day_of_month
    months = schedule.month_of_year
    days_of_week = schedule.day_of_week
    minutes, hours = sorted(minutes), sorted(hours)

    local = anchor.astimezone(tz)
    # Strictly after: a task that ran at 03:00 is not due again at that 03:00.
    cursor = local.replace(second=0, microsecond=0) + timedelta(minutes=1)
    start_date = cursor.date()

    for day_offset in range(MAX_SEARCH_DAYS):
        # Stepped as a DATE, not as a timedelta on an aware datetime: adding
        # days to the latter shifts the wall clock across a DST boundary.
        day = start_date + timedelta(days=day_offset)
        if day.month not in months or day.day not in days_of_month:
            continue
        if (day.isoweekday() % 7) not in days_of_week:  # celery: Sunday is 0
            continue
        for hour in hours:
            for minute in minutes:
                if day_offset == 0 and (hour, minute) < (cursor.hour, cursor.minute):
                    continue
                # A local time inside a DST spring-forward gap does not exist;
                # astimezone resolves it consistently rather than raising.
                # Australia/Perth has had no DST since 2009, so this is theory.
                return _localize(datetime(day.year, day.month, day.day, hour, minute),
                                 tz).astimezone(dt_timezone.utc)
    logger.error(
        f"schedule_monitor: no run of {schedule} falls within {MAX_SEARCH_DAYS} days "
        f"of {utc_str(anchor)} — the schedule cannot be evaluated."
    )
    return None


def expected_due_time(periodic_task, now):
    """
    When this task should have run by, from its own schedule:
    the first scheduled time strictly after its last run (or after the row was
    last changed/enabled if it has never run). Returns (due, anchor, anchor_label).
    """
    anchor = periodic_task.last_run_at
    label = 'last run'
    if anchor is None:
        anchor = periodic_task.date_changed or now
        label = 'enabled/changed'

    schedule = periodic_task.schedule

    due = next_fire_after(schedule, anchor)
    if due is not None:
        return due, anchor, label

    # An IntervalSchedule fires a fixed period after each run — no crontab to walk.
    run_every = getattr(schedule, 'run_every', None)
    if isinstance(run_every, timedelta):
        return anchor + run_every, anchor, label

    # Solar / clocked, or a crontab we could not walk: Celery's own estimate is
    # the only answer left. It is measured from `now`, not from the anchor.
    logger.warning(
        f"schedule_monitor: '{periodic_task.name}' uses {type(schedule).__name__}, which cannot "
        f"be walked — falling back to Celery's remaining_estimate()."
    )
    return now + schedule.remaining_estimate(anchor), anchor, label


def task_queue_name(task_name):
    """The Celery queue `task_name` is routed to, or None.

    Three of the seven monitored tasks run on relister_queue and four on
    scheduling_queue. The alert used to name scheduling_queue for all of them,
    sending whoever is on call to look at the wrong worker.
    """
    try:
        from celery import current_app
        task = current_app.tasks.get(task_name)
        if task is None:
            # Not registered in THIS process. Returning task_default_queue here
            # would name 'celery', a queue no worker in this stack consumes —
            # worse than admitting we do not know.
            logger.warning(f"schedule_monitor: task '{task_name}' is not registered in this process — queue unknown.")
            return None
        return getattr(task, 'queue', None) or current_app.conf.task_default_queue
    except Exception as exc:
        logger.warning(f"schedule_monitor: could not resolve the queue for '{task_name}': {exc}")
        return None


@shared_task(queue='scheduling_queue')
def scheduled_task_monitor():
    from django_celery_beat.models import PeriodicTask

    names = _setting('SCHEDULE_MONITOR_TASK_NAMES', DEFAULT_TASK_NAMES)
    grace_minutes = int(_setting('SCHEDULE_MONITOR_GRACE_MINUTES', 120))
    grace = timedelta(minutes=grace_minutes)
    now = timezone.now()
    summary = {}

    rows = {pt.name: pt for pt in PeriodicTask.objects.filter(name__in=names)}
    for name in names:
        pt = rows.get(name)
        key = f'schedule:{name}'
        if pt is None:
            logger.warning(f"schedule_monitor: periodic task '{name}' not found in Beat — skipped.")
            summary[name] = 'missing'
            continue
        if not pt.enabled:
            summary[name] = 'disabled'
            resolve_alert(key, note=f"Task {name} was disabled in Beat.")
            continue

        try:
            due, anchor, anchor_label = expected_due_time(pt, now)
        except Exception as exc:
            logger.error(f"schedule_monitor: could not compute schedule for '{name}': {exc}")
            summary[name] = 'error'
            continue

        if now <= due + grace:
            summary[name] = 'ok'
            resolve_alert(key, note=f"{name} ran at {utc_str(pt.last_run_at) if pt.last_run_at else 'unknown'}.")
            continue

        overdue_minutes = int((now - due).total_seconds() // 60)
        summary[name] = f'overdue {overdue_minutes}m'
        logger.error(f"schedule_monitor: '{name}' OVERDUE — expected by {utc_str(due)}, {overdue_minutes}m late.")
        tz = getattr(pt.schedule, 'tz', None)
        queue = task_queue_name(pt.task)
        raise_alert(
            key, 'team',
            f"[ALERT] Relister scheduled task did not run: {name}",
            '\n'.join([
                f"The scheduled task {name} has not run within its expected time plus a {grace_minutes}-minute grace period.",
                '',
                f"Task: {name}  ({pt.task})",
                f"  Schedule: {pt.schedule}",
                f"  {anchor_label.capitalize()}: {utc_str(anchor)}{local_suffix(anchor, tz)}",
                f"  Expected by: {utc_str(due)}{local_suffix(due, tz)}",
                f"  Overdue by: {overdue_minutes} minutes",
                f"  Queue: {queue or 'unknown'}",
                '',
                f"Check that the Celery Beat scheduler and the {queue} worker are running and the task is not erroring."
                if queue else
                'Check that the Celery Beat scheduler and the worker for this task are running and the task is not erroring.',
            ]) + '\n',
        )

    logger.info(f"schedule_monitor: {summary}")
    return summary
