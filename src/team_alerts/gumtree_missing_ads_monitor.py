"""
Daily Gumtree ⇄ database check: for every dealer with a Gumtree profile,
compare the ads Gumtree returned with the rows we hold, automatically re-sync
the dealer when ads are missing, and alert admin when ads are STILL missing a
day later.

Data: VehicleListing/gumtree_reconciliation.build_gumtree_reconciliation (the
same Gumtree⇄DB diff the dealer-diagnostics endpoint shows), fed by the last
successful GumtreeSyncRun — no ZenRows request is spent on the comparison.

Per dealer:
  missing    ad ids returned by the last successful sync that have no
             VehicleListing row (reason UNKNOWN / SYNC_FAILURE — a sync ran but
             the detail step never created the record).
  re-check   when anything is missing, the dealer's profile is fetched again
             right now (get_gumtree_listings, source 'manual') so the detail
             thread gets another chance to create the rows.
  persistent ids that were ALSO returned by a successful sync at least
             GUMTREE_MISSING_ALERT_HOURS (default 20) ago — i.e. they survived
             yesterday's run and its automatic re-check. Only these alert.

Alerts go to ADMIN_ONLY through team_alerts.alerting, key
gumtree:missing_ads:<dealer id>: one [ALERT] listing the ad ids, suppressed
while it persists (reminder after ALERT_REMIND_HOURS), [RESOLVED] when the
dealer has nothing missing.

Beat task "Daily_Gumtree_Missing_Ads_Check" (VehicleListing/apps.py) at
GUMTREE_MISSING_CHECK_HOUR_UTC (default 09:00 UTC, after the 08:00 sync).
"""
import logging
import random
import time
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .alerting import raise_alert, resolve_alert

logger = logging.getLogger('relister_views')


def _key(user):
    return f"gumtree:missing_ads:{user.id}"


def _email(user, dealer, persistent, missing, resynced):
    subject = f"[ALERT] Gumtree ads missing from the database — {dealer}"
    lines = [
        f"{len(persistent)} of {dealer}'s Gumtree ads still have no record in AutoRelister a day after they were",
        "first returned by the Gumtree check, so they are not being published or relisted.",
        '',
        f"Dealer: {dealer}  (id {user.id}, {user.email})",
        f"Still missing after the automatic re-check: {', '.join(persistent)}",
        f"Missing in total today: {len(missing)}",
        f"Automatic re-sync just now: {'started' if resynced else 'not started (fetch failed)'}",
        '',
        'The daily check re-fetches the profile automatically; if these ids are still listed tomorrow,',
        'the tech team should look at the ad detail scrape for them (logs: "gumtree_profile_listings_thread").',
    ]
    return subject, '\n'.join(lines) + '\n'


def run_missing_ads_check(now=None, resync=None):
    """One pass over every dealer with a Gumtree profile. `resync` is injectable
    (callable(profile_url, user, source)); defaults to the real fetch."""
    from VehicleListing.gumtree_reconciliation import build_gumtree_reconciliation
    from VehicleListing.models import GumtreeProfileListing, GumtreeSyncRun
    now = now or timezone.now()
    alert_after = timedelta(hours=float(getattr(settings, 'GUMTREE_MISSING_ALERT_HOURS', 20)))
    if resync is None:
        from VehicleListing.gumtree_scraper import get_gumtree_listings as resync
    summary = {'dealers': 0, 'with_missing': 0, 'resynced': 0, 'alerts': 0, 'resolved': 0}

    profiles_by_user = {}
    for p in GumtreeProfileListing.objects.select_related('user').all():
        profiles_by_user.setdefault(p.user, []).append(p)

    for user, profiles in profiles_by_user.items():
        if not (user.is_active and user.is_approved):
            continue
        summary['dealers'] += 1
        dealer = getattr(user, 'dealership_name', None) or user.email
        try:
            rec = build_gumtree_reconciliation(user)
        except Exception as exc:
            logger.error(f"gumtree_missing_ads: {dealer}: reconciliation failed: {exc}")
            continue
        missing = sorted(str(m['list_id']) for m in rec.get('missing_from_db', []))
        if not missing:
            logger.info(f"gumtree_missing_ads: {dealer}: all {rec['summary'].get('gumtree_total')} Gumtree ads are in the database.")
            if resolve_alert(_key(user), note=f"All of {dealer}'s Gumtree ads now have a database record."):
                summary['resolved'] += 1
            continue
        summary['with_missing'] += 1

        # Were any of these already returned by a successful sync a day ago?
        old_run = (
            GumtreeSyncRun.objects
            .filter(user=user, outcome='success', created_at__lte=now - alert_after)
            .order_by('-created_at').first()
        )
        old_ids = {str(i) for i in (old_run.returned_list_ids or [])} if old_run else set()
        persistent = sorted(set(missing) & old_ids)

        # Automatic re-check: fetch the profile again now so the detail step can
        # create the missing rows before tomorrow's comparison.
        resynced = False
        for profile in profiles:
            try:
                time.sleep(random.uniform(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME))
                ok, msg = resync(profile.url, user, source='manual')
                resynced = resynced or bool(ok)
                logger.info(f"gumtree_missing_ads: {dealer}: re-sync of {profile.url}: {msg}")
            except Exception as exc:
                logger.error(f"gumtree_missing_ads: {dealer}: re-sync failed: {exc}")
        if resynced:
            summary['resynced'] += 1

        if not persistent:
            logger.warning(f"gumtree_missing_ads: {dealer}: {len(missing)} ad(s) missing from the database ({', '.join(missing[:10])}) — re-synced, alert only if still missing tomorrow.")
            continue
        logger.error(f"gumtree_missing_ads: {dealer}: {len(persistent)} ad(s) STILL missing after the automatic re-check: {', '.join(persistent)}")
        subject, body = _email(user, dealer, persistent, missing, resynced)
        if raise_alert(_key(user), 'admin', subject, body) in ('sent', 'reminded', 'escalated'):
            summary['alerts'] += 1
    logger.info(f"gumtree_missing_ads: {summary}")
    return summary


@shared_task(queue='scheduling_queue')
def gumtree_missing_ads_monitor():
    try:
        return run_missing_ads_check()
    except Exception as exc:
        logger.error(f"gumtree_missing_ads: unexpected error: {exc}", exc_info=True)
        return {'error': str(exc)}
