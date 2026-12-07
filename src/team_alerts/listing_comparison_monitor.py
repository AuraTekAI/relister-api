"""
Daily ad-by-ad comparison of each dealer's Gumtree ads against what is on
Facebook, emailed to Kaz (ADMIN_ONLY) per dealer with every car named.

Data used (nothing is fetched live — both sides are already stored):
  Gumtree side   VehicleListing rows the extension published (listed_on set,
                 not sold). Photo count = len(images) saved by every scrape.
                 Photos that failed to download (VehicleListingImage slots not
                 'ready') can never reach Facebook, so they lower the expectation.
  Facebook side  FacebookListingSnapshot — the live Marketplace set the extension
                 pushes hourly, matched to our listings by matched_listing_id or
                 the stored facebook_listing_id. VehicleListing.facebook_photo_count
                 = photos the extension attached at publish time (reported with
                 the Facebook id).

Three kinds of issue, per car:
  missing_on_facebook  published in our DB but not in the dealer's live
                       Facebook set (with the extension's reason when it
                       reported one, or "needs manual recovery").
  not_in_database      live on Facebook but matched to no Gumtree ad.
  photo mismatch       Facebook has FEWER photos than it should, or MORE than
                       the Gumtree ad has now. "Should" = min(Gumtree photos,
                       photos that downloaded OK, LISTING_COMPARE_FB_PHOTO_CAP),
                       because the extension uploads at most the cap (18) — so
                       25 Gumtree photos vs 18 on Facebook is correct, 25 vs 12
                       is not. Cars published by an older extension have no
                       Facebook count and are skipped (counted as 'unknown').

A dealer whose Facebook snapshot is older than LISTING_COMPARE_SNAPSHOT_MAX_AGE_HOURS
is skipped (comparing against stale data would invent missing cars); the
"not refreshed in 24 h" alert covers that case.

One email per dealer per run when there is at least one issue, sent directly
(no open/resolve state): the job is daily, so that is at most one email per
dealer per day, and each email is the complete current list. No email = no
issues.

Beat task "Daily_Listing_Comparison" (VehicleListing/apps.py), daily at
LISTING_COMPARE_HOUR_UTC.
"""
import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db.models import Count
from django.utils import timezone

from .alerting import send_email

logger = logging.getLogger('relister_views')

NEEDS_MANUAL_RECOVERY = 'NEEDS_MANUAL_RECOVERY'
PUBLISHED_STATUSES = ('completed', NEEDS_MANUAL_RECOVERY)


def _setting(name, default):
    return getattr(settings, name, default)


# ── pure rules ───────────────────────────────────────────────────────────────

def expected_facebook_photos(source_count, ready_count, cap):
    """How many photos Facebook SHOULD have for a car: the Gumtree count, less
    any that failed to download (ready_count, None when the image pipeline has
    no record), capped at what the extension uploads."""
    usable = source_count if ready_count is None else min(source_count, ready_count)
    return max(0, min(usable, cap))


def photo_issue(source_count, ready_count, fb_count, cap):
    """(code, text) when the Facebook photo count is wrong, else None."""
    if fb_count is None:
        return None  # unknown — published before the extension reported counts
    expected = expected_facebook_photos(source_count, ready_count, cap)
    if fb_count < expected:
        why = f"Facebook cap is {cap}" if source_count > cap else "all should have uploaded"
        if ready_count is not None and ready_count < source_count:
            why = f"{source_count - ready_count} failed to download, so {expected} expected"
        return ('fewer_photos', f"Facebook has {fb_count} photos but should have {expected} (Gumtree {source_count}; {why})")
    if fb_count > source_count:
        return ('more_photos', f"Facebook has {fb_count} photos but the Gumtree ad now has only {source_count}")
    return None


def _car(listing):
    name = ' '.join(str(p) for p in (listing.year, listing.make, listing.model) if p) or f"listing {listing.id}"
    return f"{name} (id {listing.id}, Gumtree ad {listing.list_id or '?'}, FB id {listing.facebook_listing_id or '?'})"


# ── per-dealer comparison ────────────────────────────────────────────────────

def compare_dealer(user, now=None):
    """Return {'skipped': reason} or {'issues': [(code, text)], 'checked': n, 'unknown_photos': n}."""
    from VehicleListing.models import (
        FacebookListingSnapshot, UnpublishedListingSnapshot, VehicleListing, VehicleListingImage,
    )
    now = now or timezone.now()
    max_age = timedelta(hours=float(_setting('LISTING_COMPARE_SNAPSHOT_MAX_AGE_HOURS', 24)))
    cap = int(_setting('LISTING_COMPARE_FB_PHOTO_CAP', 18))

    snaps = list(FacebookListingSnapshot.objects.filter(user=user))
    if not snaps:
        return {'skipped': 'no Facebook snapshot'}
    latest = max(s.synced_at for s in snaps if s.synced_at)
    if now - latest > max_age:
        return {'skipped': f"Facebook snapshot is {(now - latest).total_seconds() / 3600:.0f} h old"}

    by_matched = {s.matched_listing_id: s for s in snaps if s.matched_listing_id}
    by_fb_id = {s.fb_listing_id: s for s in snaps}

    published = list(VehicleListing.objects.filter(
        user=user, listed_on__isnull=False, sales=False, status__in=PUBLISHED_STATUSES,
    ).select_related('vehicle').order_by('id'))
    unpublished = {u.listing_id: u for u in UnpublishedListingSnapshot.objects.filter(user=user) if u.listing_id}
    ids = [l.id for l in published]
    slot_totals = {r['listing_id']: r['n'] for r in VehicleListingImage.objects.filter(listing_id__in=ids).values('listing_id').annotate(n=Count('id'))}
    ready = {r['listing_id']: r['n'] for r in VehicleListingImage.objects.filter(
        listing_id__in=ids, status=VehicleListingImage.STATUS_READY).values('listing_id').annotate(n=Count('id'))}

    issues, unknown, seen_fb_ids = [], 0, set()
    for l in published:
        snap = by_matched.get(l.id) or (by_fb_id.get(l.facebook_listing_id) if l.facebook_listing_id else None)
        if snap is None:
            if l.status == NEEDS_MANUAL_RECOVERY:
                detail = 'needs manual recovery (the old Facebook ad was removed but the re-post did not complete)'
            elif l.id in unpublished:
                u = unpublished[l.id]
                detail = u.reason_detail or (u.get_reason_display() if u.reason else 'extension reports it as not published')
            else:
                detail = 'marked published in our database but not in the live Facebook set'
            issues.append(('missing_on_facebook', f"{_car(l)} — {detail}"))
            continue
        seen_fb_ids.add(snap.fb_listing_id)
        source_count = len(l.images or [])
        ready_count = ready.get(l.id, 0) if l.id in slot_totals else None
        if l.facebook_photo_count is None:
            unknown += 1
            continue
        found = photo_issue(source_count, ready_count, l.facebook_photo_count, cap)
        if found:
            issues.append((found[0], f"{_car(l)} — {found[1]}"))

    for s in snaps:
        if s.fb_listing_id in seen_fb_ids or s.matched_listing_id:
            continue
        issues.append(('not_in_database', f"{s.title or 'untitled'} (FB id {s.fb_listing_id}, {s.price or 'no price'}) — live on Facebook but matched to no Gumtree ad"))

    return {'issues': issues, 'checked': len(published), 'unknown_photos': unknown, 'facebook_live': len(snaps)}


LABELS = {
    'missing_on_facebook': 'NOT ON FACEBOOK',
    'fewer_photos': 'FEWER PHOTOS ON FACEBOOK THAN EXPECTED',
    'more_photos': 'MORE PHOTOS ON FACEBOOK THAN THE GUMTREE AD',
    'not_in_database': 'ON FACEBOOK BUT NOT MATCHED TO A GUMTREE AD',
}


def _email(user, result):
    dealer = getattr(user, 'dealership_name', None) or user.email
    issues = result['issues']
    subject = f"[ALERT] Listing mismatches — {dealer}: {len(issues)} issue(s)"
    lines = [
        f"Daily Gumtree ⇄ Facebook comparison for {dealer} (id {user.id}, {user.email}).",
        f"Checked {result['checked']} published cars against {result['facebook_live']} live Facebook listings; {len(issues)} issue(s).",
    ]
    if result['unknown_photos']:
        lines.append(f"({result['unknown_photos']} car(s) have no Facebook photo count yet — published before the extension reported it — so their photos were not compared.)")
    for code, label in LABELS.items():
        rows = [text for c, text in issues if c == code]
        if rows:
            lines += ['', f"{label} ({len(rows)}):"] + [f"  - {t}" for t in rows]
    lines += ['', 'This email is sent once a day while issues exist; no email means everything matched.']
    return subject, '\n'.join(lines) + '\n'


def run_listing_comparison(now=None):
    """Compare every dealer that has a Facebook snapshot; one email per dealer with issues."""
    from accounts.models import User
    from VehicleListing.models import FacebookListingSnapshot
    now = now or timezone.now()
    summary = {'dealers': 0, 'skipped': {}, 'emails': 0, 'issues': 0, 'failed_sends': 0}
    user_ids = FacebookListingSnapshot.objects.values_list('user_id', flat=True).distinct()
    for user in User.objects.filter(id__in=list(user_ids)).order_by('id'):
        summary['dealers'] += 1
        try:
            result = compare_dealer(user, now)
        except Exception as exc:
            logger.error(f"listing_comparison: dealer {user.id} failed: {type(exc).__name__}: {exc}")
            summary['skipped'][user.id] = f"error: {exc}"
            continue
        if 'skipped' in result:
            summary['skipped'][user.id] = result['skipped']
            continue
        if not result['issues']:
            continue
        summary['issues'] += len(result['issues'])
        subject, body = _email(user, result)
        if send_email('admin', subject, body):
            summary['emails'] += 1
        else:
            summary['failed_sends'] += 1
    logger.info(f"listing_comparison: {summary}")
    return summary


@shared_task(queue='scheduling_queue')
def listing_comparison_monitor():
    return run_listing_comparison()
