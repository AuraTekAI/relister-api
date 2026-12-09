"""
Stale dealer data: alert admin when a dealer's Gumtree ads have not been fetched,
or their extension has not reported in, for more than 24 hours on a working day.

Nothing new is stored — both timestamps already exist:
  Gumtree    GumtreeSyncRun (append-only log of every fetch, with outcome).
             "Last refreshed" = the newest run that succeeded ('success' or
             'empty'); failed fetches have their own alert
             (gumtree_listing_monitor: "Gumtree check failing").
  Extension  ExtensionSyncStatus.synced_at, upserted on EVERY report the
             extension pushes (POST fb-snapshot/, hourly while it runs, and
             status-only reports when Facebook cannot be loaded).

Who is checked: active, approved dealers whose trial has not expired. The
Gumtree check applies to dealers with a Gumtree profile; the extension check to
dealers whose extension has reported at least once (a dealer who never
installed it is not "stale").

Working days: the job does nothing on Saturday/Sunday (Sydney time). Dealers
close over the weekend, so on Monday the extension cutoff reaches back over the
weekend (STALE_DEALER_WEEKEND_HOURS) — a dealer who last reported on Friday is
not stale on Monday morning, but one silent since Thursday is. The Gumtree
fetch runs on the server every day, so its cutoff is always 24 hours.

Alerts go through team_alerts.alerting (ADMIN_ONLY): one [ALERT] when the data
first goes stale, a [STILL FAILING] reminder after ALERT_REMIND_HOURS, and a
[RESOLVED] on the first run that sees fresh data. Keys:
  stale:gumtree:<dealer id>     stale:extension:<dealer id>

Beat task "Daily_Stale_Dealer_Check" (VehicleListing/apps.py) at
STALE_DEALER_CHECK_HOUR_UTC.
"""
import logging
from datetime import timedelta
from zoneinfo import ZoneInfo

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .alerting import raise_alert, resolve_alert

logger = logging.getLogger('relister_views')

SYDNEY = ZoneInfo('Australia/Sydney')
ACTIVE_STATUSES = ('trial', 'active')


def _setting(name, default):
    return getattr(settings, name, default)


# ── pure rules ───────────────────────────────────────────────────────────────

def is_working_day(now):
    """Monday–Friday in Sydney."""
    return now.astimezone(SYDNEY).weekday() < 5


def extension_cutoff(now, stale_hours, weekend_hours):
    """Reports older than this are stale. On Monday the window reaches back over
    the weekend so a Friday report does not count as stale."""
    hours = weekend_hours if now.astimezone(SYDNEY).weekday() == 0 else stale_hours
    return now - timedelta(hours=hours)


def _fmt(dt):
    return dt.astimezone(SYDNEY).strftime('%a %d %b %Y %H:%M') + ' Sydney' if dt else 'never'


def _age(now, dt):
    return f"{(now - dt).total_seconds() / 3600:.0f} h ago" if dt else 'never'


# ── emails ───────────────────────────────────────────────────────────────────

def _gumtree_email(dealer, user, last_ok, last_any, now):
    subject = f"[ALERT] Gumtree ads not refreshed — {dealer}"
    body = '\n'.join([
        f"{dealer}'s Gumtree ads have not been refreshed for over {_setting('STALE_DEALER_HOURS', 24):g} hours.",
        '',
        f"Dealer: {dealer}  (id {user.id}, {user.email})",
        f"Last successful Gumtree fetch: {_fmt(last_ok)} ({_age(now, last_ok)})",
        f"Last fetch attempt of any kind: {_fmt(last_any)} ({_age(now, last_any)})"
        + (' — attempts are FAILING; see the "Gumtree check failing" alert' if last_any and (not last_ok or last_any > last_ok) else ''),
        '',
        'Until the fetch runs again, price and photo changes on Gumtree are not picked up and removed ads are not',
        'marked sold. Check the scheduled Gumtree task (Beat / worker) and the dealer\'s profile URL.',
    ]) + '\n'
    return subject, body


def _extension_email(dealer, user, sync, now):
    subject = f"[ALERT] Extension not reporting — {dealer}"
    body = '\n'.join([
        f"{dealer}'s browser extension has not contacted the backend for over {_setting('STALE_DEALER_HOURS', 24):g} hours (working days).",
        '',
        f"Dealer: {dealer}  (id {user.id}, {user.email})",
        f"Last report: {_fmt(sync.synced_at)} ({_age(now, sync.synced_at)})",
        f"Last reported status: {sync.status}{f' — {sync.status_detail}' if sync.status_detail else ''}",
        f"Extension version: {sync.extension_version or 'unknown'}",
        '',
        'While the extension is not running nothing is published, relisted or checked on Facebook for this dealer.',
        'admin → dealer: is Chrome open with the extension side panel on, and are they logged in?',
    ]) + '\n'
    return subject, body


# ── check ────────────────────────────────────────────────────────────────────

def check_stale_dealers(now=None):
    """Returns a summary dict. Does nothing on weekends."""
    from accounts.models import User
    from VehicleListing.models import ExtensionSyncStatus, GumtreeProfileListing, GumtreeSyncRun

    now = now or timezone.now()
    summary = {'working_day': is_working_day(now), 'checked': 0, 'gumtree': {}, 'extension': {}}
    if not summary['working_day']:
        logger.info('stale_dealer_monitor: weekend in Sydney — skipped.')
        return summary

    stale_hours = float(_setting('STALE_DEALER_HOURS', 24))
    weekend_hours = float(_setting('STALE_DEALER_WEEKEND_HOURS', 72))
    gumtree_cutoff = now - timedelta(hours=stale_hours)
    ext_cutoff = extension_cutoff(now, stale_hours, weekend_hours)

    dealers = User.objects.filter(
        is_active=True, is_approved=True, is_superuser=False, account_status__in=ACTIVE_STATUSES,
    ).order_by('id')
    with_gumtree = set(GumtreeProfileListing.objects.values_list('user_id', flat=True))
    syncs = {s.user_id: s for s in ExtensionSyncStatus.objects.all()}

    for user in dealers:
        summary['checked'] += 1
        dealer = getattr(user, 'dealership_name', None) or user.email

        if user.id in with_gumtree:
            runs = GumtreeSyncRun.objects.filter(user=user).order_by('-created_at')
            last_any = runs.values_list('created_at', flat=True).first()
            last_ok = runs.filter(outcome__in=('success', 'empty')).values_list('created_at', flat=True).first()
            key = f'stale:gumtree:{user.id}'
            if last_ok is None or last_ok < gumtree_cutoff:
                subject, body = _gumtree_email(dealer, user, last_ok, last_any, now)
                summary['gumtree'][user.id] = raise_alert(key, 'admin', subject, body)
            else:
                resolve_alert(key, note=f"Gumtree ads for {dealer} were fetched at {_fmt(last_ok)}.")
                summary['gumtree'][user.id] = 'ok'

        sync = syncs.get(user.id)
        if sync is not None:
            key = f'stale:extension:{user.id}'
            if sync.synced_at is None or sync.synced_at < ext_cutoff:
                subject, body = _extension_email(dealer, user, sync, now)
                summary['extension'][user.id] = raise_alert(key, 'admin', subject, body)
            else:
                resolve_alert(key, note=f"{dealer}'s extension reported at {_fmt(sync.synced_at)}.")
                summary['extension'][user.id] = 'ok'

    logger.info(f"stale_dealer_monitor: {summary}")
    return summary


@shared_task(queue='scheduling_queue')
def stale_dealer_monitor():
    return check_stale_dealers()
