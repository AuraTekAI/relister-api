"""
Monthly reliability report — Beat task "monthly_report_of_relister".

Runs on the 1st of each month and always covers the PREVIOUS calendar month in
Australia/Perth (settings.TIME_ZONE), so the 1 January run reports December.
One email goes to ADMIN_ONLY (the client) with a section per dealer plus a
system-wide summary — dealers are never emailed from here.

Nothing new is recorded and no new tracking is added: every number is read from
tables that already exist.

    VehicleListing          totals, new, sold, failed, updated
    DailyActiveUser         listed / relisted / deleted counts per day
                            (extension_logs.activity writes one row per day)
    GumtreeSyncRun          every Gumtree check: success / empty / failed,
                            ads returned, HTTP status, rejection error
    ExtensionSyncStatus     the dealer's live Facebook count
    FailureEvent            publish / delete / form-fill failures
    FacebookAccountEvent    Facebook account problems
    TeamAlertLog            alerts actually emailed about this dealer

Two deliberate choices in how the numbers are presented:

  * An 'empty' Gumtree check (HTTP 200, zero ads) is counted and shown in its
    OWN column, never folded into "successful". A dealer who normally has ads
    and suddenly returns zero is the Motoroo failure mode (Dec 2026): it was
    invisible for 11 days precisely because empty was treated as success.
    `zero_ad_days` makes it visible on the report instead.
  * Reliability is "checks that answered" (success + empty) over all checks,
    which measures the fetch pipeline. The separate `zero_ad_days` line is what
    tells you whether the data itself was any good.

Price changes: the schema keeps no price history — FacebookListingSnapshot is
unique per (user, fb_listing_id), so it holds current state only. The report
therefore gives "listings updated" (a row written again during the month) and
says plainly that per-price before/after cannot be reconstructed. Adding a
price-history table is the only way to report item 6 in full.
"""
import logging
from calendar import monthrange
from datetime import datetime, timedelta

from celery import shared_task
from django.conf import settings
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .alerting import send_email

logger = logging.getLogger('relister_views')

ACTIVE_STATUSES = ('trial', 'active')


# ── period ───────────────────────────────────────────────────────────────────

def previous_month_range(today=None):
    """(start, end, label) for the previous calendar month in local time.
    Half-open: start <= x < end. `today` is a date (defaults to local today)."""
    today = today or timezone.localdate()
    first_of_this_month = today.replace(day=1)
    last_of_prev = first_of_this_month - timedelta(days=1)
    start_date = last_of_prev.replace(day=1)
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime(start_date.year, start_date.month, 1), tz)
    end = timezone.make_aware(datetime(first_of_this_month.year, first_of_this_month.month, 1), tz)
    return start, end, start_date.strftime('%B %Y')


def _pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else None


# ── per-dealer figures ───────────────────────────────────────────────────────

def dealer_report(user, start, end):
    """Every figure for one dealer over [start, end). Read-only."""
    from VehicleListing.models import ExtensionSyncStatus, GumtreeSyncRun, VehicleListing
    from extension_logs.models import DailyActiveUser
    from .models import FacebookAccountEvent, FailureEvent, TeamAlertLog

    listings = VehicleListing.objects.filter(user=user)
    in_month = Q(created_at__gte=start, created_at__lt=end)

    # Listings ---------------------------------------------------------------
    total = listings.count()
    new_added = listings.filter(in_month).count()
    sold = listings.filter(sold_at__gte=start, sold_at__lt=end).count()
    failed = listings.filter(status='failed').count()
    removed = listings.filter(status__in=VehicleListing.STATUS_WITHDRAWN).count()
    # "Updated" = an existing row (created before the month) written again
    # during it. Any field, not just price — see the module docstring.
    updated = listings.filter(
        created_at__lt=start, updated_at__gte=start, updated_at__lt=end
    ).count()
    flagged_changed = listings.filter(is_changed=True).count()

    # Deliveries (what the extension actually did) ---------------------------
    activity = DailyActiveUser.objects.filter(
        user=user, date__gte=start.date(), date__lt=end.date()
    ).aggregate(
        listed=Sum('listed_count'), relisted=Sum('relisted_count'),
        deleted=Sum('deleted_count'), active_days=Count('id', filter=Q(active=True)),
    )
    listed = activity['listed'] or 0
    relisted = activity['relisted'] or 0
    deliveries = listed + relisted

    # Gumtree checks ---------------------------------------------------------
    runs = GumtreeSyncRun.objects.filter(user=user, created_at__gte=start, created_at__lt=end)
    by_outcome = runs.aggregate(
        success=Count('id', filter=Q(outcome='success')),
        empty=Count('id', filter=Q(outcome='empty')),
        failed=Count('id', filter=Q(outcome='failed')),
    )
    checks_total = by_outcome['success'] + by_outcome['empty'] + by_outcome['failed']
    answered = by_outcome['success'] + by_outcome['empty']
    best = runs.filter(outcome='success').order_by('-fetched_count').values_list('fetched_count', flat=True).first()
    last_good = runs.filter(outcome='success').order_by('-created_at').first()
    errors = list(
        runs.filter(outcome='failed').exclude(error_detail=None)
        .order_by('-created_at').values_list('http_status', 'error_detail')[:3]
    )

    # Facebook ---------------------------------------------------------------
    sync = ExtensionSyncStatus.objects.filter(user=user).first()

    # Failures and alerts ----------------------------------------------------
    failure_rows = FailureEvent.objects.filter(
        user=user, occurred_at__gte=start, occurred_at__lt=end
    ).values('kind').annotate(n=Count('id'))
    failures = {r['kind']: r['n'] for r in failure_rows}
    account_issues = FacebookAccountEvent.objects.filter(
        user=user, detected_at__gte=start, detected_at__lt=end
    ).count()
    alerts_sent = TeamAlertLog.objects.filter(
        user=user, sent_at__gte=start, sent_at__lt=end
    ).count()

    return {
        'user_id': user.id,
        'dealer': getattr(user, 'dealership_name', None) or user.email,
        'email': user.email,
        'listings': {
            'total': total, 'new': new_added, 'sold': sold, 'failed': failed,
            'removed': removed, 'updated': updated, 'flagged_changed': flagged_changed,
        },
        'deliveries': {
            'published': listed, 'relisted': relisted, 'total': deliveries,
            'deleted': activity['deleted'] or 0, 'active_days': activity['active_days'] or 0,
        },
        'gumtree': {
            'checks': checks_total,
            'success': by_outcome['success'],
            'zero_ad_days': by_outcome['empty'],
            'failed': by_outcome['failed'],
            'reliability_pct': _pct(answered, checks_total),
            'peak_ads': best,
            'last_good_at': last_good.created_at if last_good else None,
            'last_good_count': last_good.fetched_count if last_good else None,
            'errors': errors,
        },
        'facebook': {
            'live': getattr(sync, 'fb_count', None),
            'unpublished': getattr(sync, 'unpublished_count', None),
            'status': getattr(sync, 'status', None),
            'version': getattr(sync, 'extension_version', None),
        },
        'problems': {
            'publish_failed': failures.get('publish', 0),
            'delete_failed': failures.get('delete', 0),
            'form_fill_failed': failures.get('form_fill', 0),
            'account_issues': account_issues,
            'alerts_sent': alerts_sent,
        },
    }


def build_report(start, end, label):
    """The whole report: one entry per active dealer plus a system summary."""
    from django.contrib.auth import get_user_model

    dealers = get_user_model().objects.filter(
        is_active=True, is_approved=True, is_superuser=False,
        account_status__in=ACTIVE_STATUSES,
    ).order_by('id')

    rows = []
    for user in dealers:
        try:
            rows.append(dealer_report(user, start, end))
        except Exception as exc:  # one bad dealer must not lose the whole report
            logger.error(f"monthly_report: dealer {user.id} skipped: {type(exc).__name__}: {exc}", exc_info=True)

    checks = sum(r['gumtree']['checks'] for r in rows)
    answered = sum(r['gumtree']['success'] + r['gumtree']['zero_ad_days'] for r in rows)
    system = {
        'dealers': len(rows),
        'listings_total': sum(r['listings']['total'] for r in rows),
        'listings_new': sum(r['listings']['new'] for r in rows),
        'listings_sold': sum(r['listings']['sold'] for r in rows),
        'deliveries': sum(r['deliveries']['total'] for r in rows),
        'checks': checks,
        'checks_failed': sum(r['gumtree']['failed'] for r in rows),
        'zero_ad_days': sum(r['gumtree']['zero_ad_days'] for r in rows),
        'reliability_pct': _pct(answered, checks),
        'failures': sum(
            r['problems']['publish_failed'] + r['problems']['delete_failed']
            + r['problems']['form_fill_failed'] for r in rows
        ),
        'alerts_sent': sum(r['problems']['alerts_sent'] for r in rows),
        # Dealers whose checks answered but returned no ads all month, despite
        # having had ads before — the failure mode that hides behind "success".
        'silent_zero_dealers': [
            r['dealer'] for r in rows
            if r['gumtree']['zero_ad_days'] and not r['gumtree']['success']
        ],
    }
    return {'period': label, 'start': start, 'end': end, 'dealers': rows, 'system': system}


# ── rendering ────────────────────────────────────────────────────────────────

def _fmt_dt(value):
    return timezone.localtime(value).strftime('%d %b %Y %H:%M') if value else '—'


def _fmt_pct(value):
    return f"{value}%" if value is not None else '—'


def render_text(report):
    s = report['system']
    out = [
        f"AutoRelister monthly report — {report['period']}",
        '=' * 58,
        '',
        'OVERALL',
        f"  Dealers reported            {s['dealers']}",
        f"  Listings held               {s['listings_total']}",
        f"  New listings added          {s['listings_new']}",
        f"  Sold / removed              {s['listings_sold']}",
        f"  Deliveries to Facebook      {s['deliveries']}",
        f"  Gumtree checks run          {s['checks']}",
        f"  Checks that failed          {s['checks_failed']}",
        f"  Checks returning no ads     {s['zero_ad_days']}",
        f"  Check reliability           {_fmt_pct(s['reliability_pct'])}",
        f"  Publish/delete failures     {s['failures']}",
        f"  Alert emails sent           {s['alerts_sent']}",
    ]
    if s['silent_zero_dealers']:
        out += ['', '  NEEDS ATTENTION — returned no ads for the whole month:']
        out += [f"    - {d}" for d in s['silent_zero_dealers']]
    out += ['', 'PER DEALER', '-' * 58]
    for r in report['dealers']:
        g, l, d, p = r['gumtree'], r['listings'], r['deliveries'], r['problems']
        out += [
            '',
            f"{r['dealer']}  (id {r['user_id']})",
            f"  Listings: {l['total']} held, {l['new']} new, {l['sold']} sold, "
            f"{l['removed']} removed, {l['failed']} failed, {l['updated']} updated",
            f"  Delivered: {d['total']} to Facebook ({d['published']} new, {d['relisted']} relisted), "
            f"{d['deleted']} deleted, active on {d['active_days']} days",
            f"  Facebook now: {r['facebook']['live'] if r['facebook']['live'] is not None else '—'} live, "
            f"{r['facebook']['unpublished'] if r['facebook']['unpublished'] is not None else '—'} unpublished "
            f"(extension {r['facebook']['version'] or '—'}, status {r['facebook']['status'] or '—'})",
            f"  Gumtree checks: {g['checks']} run — {g['success']} with ads, "
            f"{g['zero_ad_days']} returned none, {g['failed']} failed "
            f"({_fmt_pct(g['reliability_pct'])} answered)",
            f"  Last check with ads: {_fmt_dt(g['last_good_at'])}"
            + (f" ({g['last_good_count']} ads)" if g['last_good_count'] is not None else ''),
            f"  Problems: {p['publish_failed']} publish, {p['delete_failed']} delete, "
            f"{p['form_fill_failed']} form-fill, {p['account_issues']} account, "
            f"{p['alerts_sent']} alerts sent",
        ]
        for status, detail in g['errors']:
            out.append(f"    error: HTTP {status or 'n/a'} — {(detail or '')[:120]}")
    out += [
        '', '-' * 58,
        'Note: per-listing price changes are not reported — no price history is',
        'stored, so "updated" counts any change to a listing, not price alone.',
        f"Generated {_fmt_dt(timezone.now())}.",
    ]
    return '\n'.join(out) + '\n'


_CSS = (
    "body{font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#1f2933;line-height:1.5}"
    "h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:28px 0 8px;color:#334e68}"
    "table{border-collapse:collapse;width:100%;margin:8px 0;font-size:13px}"
    "th,td{border:1px solid #d9e2ec;padding:6px 9px;text-align:left}"
    "th{background:#f0f4f8;font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums}"
    ".sub{color:#627d98;font-size:13px;margin:0 0 16px}"
    ".warn{background:#fff4e5;border-left:4px solid #e8833a;padding:10px 14px;margin:14px 0;font-size:13px}"
    ".foot{color:#829ab1;font-size:12px;margin-top:26px;border-top:1px solid #d9e2ec;padding-top:10px}"
)


def _esc(value):
    from django.utils.html import escape
    return escape('—' if value is None else str(value))


def render_html(report):
    s = report['system']
    rows = ''.join(
        f"<tr><td>{_esc(k)}</td><td class='n'>{_esc(v)}</td></tr>" for k, v in [
            ('Dealers reported', s['dealers']),
            ('Listings held', s['listings_total']),
            ('New listings added', s['listings_new']),
            ('Sold / removed', s['listings_sold']),
            ('Deliveries to Facebook', s['deliveries']),
            ('Gumtree checks run', s['checks']),
            ('Checks that failed', s['checks_failed']),
            ('Checks returning no ads', s['zero_ad_days']),
            ('Check reliability', _fmt_pct(s['reliability_pct'])),
            ('Publish / delete failures', s['failures']),
            ('Alert emails sent', s['alerts_sent']),
        ]
    )
    warn = ''
    if s['silent_zero_dealers']:
        names = ', '.join(_esc(d) for d in s['silent_zero_dealers'])
        warn = (f"<div class='warn'><b>Needs attention.</b> These dealers' checks ran without error but "
                f"returned no ads for the entire month: {names}.</div>")

    head = ('<tr><th>Dealer</th><th>Held</th><th>New</th><th>Sold</th><th>Delivered</th>'
            '<th>FB live</th><th>Checks</th><th>No ads</th><th>Failed</th><th>Reliability</th></tr>')
    body = ''
    for r in report['dealers']:
        g, l = r['gumtree'], r['listings']
        body += (
            f"<tr><td>{_esc(r['dealer'])}</td>"
            f"<td class='n'>{_esc(l['total'])}</td><td class='n'>{_esc(l['new'])}</td>"
            f"<td class='n'>{_esc(l['sold'])}</td><td class='n'>{_esc(r['deliveries']['total'])}</td>"
            f"<td class='n'>{_esc(r['facebook']['live'])}</td><td class='n'>{_esc(g['checks'])}</td>"
            f"<td class='n'>{_esc(g['zero_ad_days'])}</td><td class='n'>{_esc(g['failed'])}</td>"
            f"<td class='n'>{_esc(_fmt_pct(g['reliability_pct']))}</td></tr>"
        )

    detail = ''
    for r in report['dealers']:
        g, l, d, p = r['gumtree'], r['listings'], r['deliveries'], r['problems']
        errs = ''.join(
            f"<li>HTTP {_esc(st)} — {_esc((dt or '')[:160])}</li>" for st, dt in g['errors']
        )
        detail += (
            f"<h2>{_esc(r['dealer'])}</h2>"
            f"<table>"
            f"<tr><th>Listings</th><td>{_esc(l['total'])} held · {_esc(l['new'])} new · {_esc(l['sold'])} sold · "
            f"{_esc(l['removed'])} removed · {_esc(l['failed'])} failed · {_esc(l['updated'])} updated</td></tr>"
            f"<tr><th>Delivered</th><td>{_esc(d['total'])} to Facebook ({_esc(d['published'])} new, "
            f"{_esc(d['relisted'])} relisted) · {_esc(d['deleted'])} deleted · active {_esc(d['active_days'])} days</td></tr>"
            f"<tr><th>Facebook</th><td>{_esc(r['facebook']['live'])} live · "
            f"{_esc(r['facebook']['unpublished'])} unpublished · extension {_esc(r['facebook']['version'])} · "
            f"status {_esc(r['facebook']['status'])}</td></tr>"
            f"<tr><th>Gumtree checks</th><td>{_esc(g['checks'])} run · {_esc(g['success'])} with ads · "
            f"{_esc(g['zero_ad_days'])} returned none · {_esc(g['failed'])} failed · "
            f"{_esc(_fmt_pct(g['reliability_pct']))} answered</td></tr>"
            f"<tr><th>Last check with ads</th><td>{_esc(_fmt_dt(g['last_good_at']))}"
            + (f" ({_esc(g['last_good_count'])} ads)" if g['last_good_count'] is not None else '')
            + f"</td></tr>"
            f"<tr><th>Problems</th><td>{_esc(p['publish_failed'])} publish · {_esc(p['delete_failed'])} delete · "
            f"{_esc(p['form_fill_failed'])} form-fill · {_esc(p['account_issues'])} account · "
            f"{_esc(p['alerts_sent'])} alerts sent</td></tr>"
            + (f"<tr><th>Errors seen</th><td><ul>{errs}</ul></td></tr>" if errs else '')
            + f"</table>"
        )

    return (
        f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{_CSS}</style></head><body>"
        f"<h1>AutoRelister monthly report</h1>"
        f"<p class='sub'>{_esc(report['period'])} · all figures cover that calendar month (Perth time)</p>"
        f"{warn}"
        f"<h2>Overall</h2><table>{rows}</table>"
        f"<h2>Dealers at a glance</h2><table>{head}{body}</table>"
        f"{detail}"
        f"<p class='foot'>Per-listing price changes are not reported: no price history is stored, so "
        f"&ldquo;updated&rdquo; counts any change to a listing, not price alone. "
        f"Generated {_esc(_fmt_dt(timezone.now()))}.</p>"
        f"</body></html>"
    )


# ── task ─────────────────────────────────────────────────────────────────────

@shared_task(name='team_alerts.monthly_report.monthly_report_of_relister')
def monthly_report_of_relister(today=None):
    """Beat task "monthly_report_of_relister" — 1st of the month, previous month.
    Never raises: a reporting problem must not take the worker down."""
    try:
        start, end, label = previous_month_range(today)
        report = build_report(start, end, label)
        subject = f"[REPORT] AutoRelister monthly report — {label}"
        sent = send_email(
            'admin', subject, render_text(report), html_body=render_html(report),
        )
        logger.info(
            f"monthly_report_of_relister: {label} — {report['system']['dealers']} dealers, "
            f"{report['system']['checks']} checks, sent={sent}"
        )
        return {'period': label, 'dealers': report['system']['dealers'], 'sent': sent}
    except Exception as exc:
        logger.error(f"monthly_report_of_relister: failed: {type(exc).__name__}: {exc}", exc_info=True)
        return {'sent': False, 'error': str(exc)}
