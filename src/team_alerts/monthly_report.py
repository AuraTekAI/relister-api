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
            f"{d['deleted']} deleted, active on {d['active_days']} "
            f"day{'s' if d['active_days'] != 1 else ''}",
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


def _esc(value):
    from django.utils.html import escape
    return escape('—' if value is None else str(value))


# ── email-safe styling ───────────────────────────────────────────────────────
# Gmail and Outlook strip <style> blocks, so every rule is inlined and the
# layout is built from tables, not flex/grid. Status colours are the reserved
# status palette and each badge carries an icon AND a word, so meaning is never
# colour alone (warning/serious sit below 3:1 on a light surface by design).

FONT = "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
# Short stack for the dense glance table: every cell needs its own inline font
# (Outlook will not inherit one), and the long stack above repeated across
# 9 cells x 60+ dealers is what pushes the email past Gmail's clipping limit.
FONT_D = 'font-family:Arial,Helvetica,sans-serif'
INK = '#1f2933'          # body text
INK_SOFT = '#627d98'     # secondary text
INK_FAINT = '#829ab1'    # footnotes
LINE = '#d9e2ec'         # borders
SURFACE = '#f0f4f8'      # page behind the card
HEADER_BG = '#102a43'    # header band
GOOD, WARNING, CRITICAL = '#0aac23', '#fbb315', '#dc3c3d'


# Gmail stops rendering a message at ~102 KB and shows "[Message clipped]",
# hiding everything after it — on a 60-dealer month that would cut the report in
# half. The budget below is deliberately under that, leaving room for the
# plain-text part and transport encoding.
_CLIP_LIMIT_BYTES = 95 * 1024
# Rough size of the fixed chrome (doctype, head, header band, section titles,
# footer) that render_html adds around the measured pieces.
_SHELL_BYTES = 3 * 1024


def _clip_limit_bytes():
    return max(16 * 1024, int(getattr(settings, 'MONTHLY_REPORT_MAX_BYTES', _CLIP_LIMIT_BYTES)))


def _dealer_status(r):
    """(label, icon, colour) — the reserved status palette, with a word beside it."""
    g = r['gumtree']
    if g['checks'] and not g['success']:
        return 'No ads all month', '&#9632;', CRITICAL
    if g['failed'] or g['zero_ad_days']:
        return 'Some checks missed', '&#9650;', WARNING
    if not g['checks']:
        return 'No checks run', '&#9650;', WARNING
    return 'Healthy', '&#9679;', GOOD


def _tile(label, value, accent=INK):
    return (
        f"<td width='33%' valign='top' style='padding:0 6px 12px'>"
        f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        f"style='background:#ffffff;border:1px solid {LINE};border-radius:8px'>"
        f"<tr><td style='padding:12px 14px'>"
        f"<div style=\"{FONT};font-size:11px;letter-spacing:.04em;text-transform:uppercase;"
        f"color:{INK_SOFT};padding-bottom:4px\">{_esc(label)}</div>"
        f"<div style=\"{FONT};font-size:24px;font-weight:600;color:{accent};line-height:1.1\">"
        f"{_esc(value)}</div>"
        f"</td></tr></table></td>"
    )


def _tile_row(tiles):
    cells = ''.join(tiles)
    filler = "<td width='33%'></td>" * (3 - len(tiles))
    return (f"<tr><td style='padding:0 20px'><table role='presentation' width='100%' "
            f"cellpadding='0' cellspacing='0'><tr>{cells}{filler}</tr></table></td></tr>")


def _section(title):
    return (f"<tr><td style=\"{FONT};padding:18px 26px 6px;font-size:15px;font-weight:600;"
            f"color:{HEADER_BG}\">{_esc(title)}</td></tr>")


def _kv(label, value):
    return (f"<tr>"
            f"<td style=\"{FONT};font-size:13px;color:{INK_SOFT};padding:5px 10px 5px 0;"
            f"white-space:nowrap;vertical-align:top;width:150px\">{_esc(label)}</td>"
            f"<td style=\"{FONT};font-size:13px;color:{INK};padding:5px 0\">{value}</td>"
            f"</tr>")

def _dealer_card(r):
    """One dealer's detail card. Module level so render_html can measure its
    length against the email size budget before deciding to include it."""
    g, l, d, p, fb = r['gumtree'], r['listings'], r['deliveries'], r['problems'], r['facebook']
    label, icon, colour = _dealer_status(r)
    errs = ''.join(
        f"<div style=\"{FONT};font-size:12px;color:{INK_SOFT};padding-top:3px\">"
        f"HTTP {_esc(st)} — {_esc((dt or '')[:150])}</div>"
        for st, dt in g['errors']
    )
    rows = (
        _kv('Listings', f"{_esc(l['total'])} held &middot; {_esc(l['new'])} new &middot; "
                        f"{_esc(l['sold'])} sold &middot; {_esc(l['removed'])} removed &middot; "
                        f"{_esc(l['failed'])} failed &middot; {_esc(l['updated'])} updated")
        + _kv('Delivered', f"<b>{_esc(d['total'])}</b> to Facebook "
                           f"({_esc(d['published'])} new, {_esc(d['relisted'])} relisted) &middot; "
                           f"{_esc(d['deleted'])} deleted &middot; active {_esc(d['active_days'])} "
                               f"day{'s' if d['active_days'] != 1 else ''}")
        + _kv('Facebook now', f"{_esc(fb['live'])} live &middot; {_esc(fb['unpublished'])} unpublished "
                              f"&middot; extension {_esc(fb['version'])} &middot; status {_esc(fb['status'])}")
        + _kv('Gumtree checks', f"{_esc(g['checks'])} run &middot; {_esc(g['success'])} with ads &middot; "
                                f"<span style='color:{WARNING if g['zero_ad_days'] else INK}'>"
                                f"{_esc(g['zero_ad_days'])} returned none</span> &middot; "
                                f"<span style='color:{CRITICAL if g['failed'] else INK}'>"
                                f"{_esc(g['failed'])} failed</span> &middot; "
                                f"{_esc(_fmt_pct(g['reliability_pct']))} answered")
        + _kv('Last check with ads', _esc(_fmt_dt(g['last_good_at']))
              + (f" ({_esc(g['last_good_count'])} ads)" if g['last_good_count'] is not None else ''))
        + _kv('Problems', f"{_esc(p['publish_failed'])} publish &middot; {_esc(p['delete_failed'])} delete "
                          f"&middot; {_esc(p['form_fill_failed'])} form-fill &middot; "
                          f"{_esc(p['account_issues'])} account &middot; {_esc(p['alerts_sent'])} alerts sent")
        + (_kv('Errors seen', errs) if errs else '')
    )
    return (
        f"<tr><td style='padding:0 20px 12px'>"
        f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        f"style='background:#ffffff;border:1px solid {LINE};border-radius:8px'>"
        f"<tr><td style='padding:14px 16px 10px;border-bottom:1px solid {LINE}'>"
        f"<span style=\"{FONT};font-size:14px;font-weight:600;color:{HEADER_BG}\">"
        f"{_esc(r['dealer'])}</span>"
        f"<span style=\"{FONT};font-size:12px;color:{colour};padding-left:8px\">"
        f"{icon}&nbsp;{_esc(label)}</span>"
        f"</td></tr>"
        f"<tr><td style='padding:10px 16px 14px'>"
        f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'>{rows}</table>"
        f"</td></tr></table></td></tr>"
    )


def render_html(report):
    s = report['system']
    period = _esc(report['period'])

    # Banner — only when something actually needs the client's attention.
    banner = ''
    if s['silent_zero_dealers']:
        names = ', '.join(_esc(d) for d in s['silent_zero_dealers'])
        banner = (
            f"<tr><td style='padding:16px 20px 0'>"
            f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
            f"style='background:#fff5f5;border:1px solid #f5c2c2;border-left:4px solid {CRITICAL};"
            f"border-radius:6px'><tr><td style='padding:12px 14px'>"
            f"<div style=\"{FONT};font-size:13px;font-weight:600;color:{CRITICAL};padding-bottom:3px\">"
            f"&#9632;&nbsp; Needs attention</div>"
            f"<div style=\"{FONT};font-size:13px;color:{INK};line-height:1.5\">"
            f"These dealers' checks ran without error but returned no ads for the whole month: "
            f"<b>{names}</b>.</div>"
            f"</td></tr></table></td></tr>"
        )

    # Headline figures, three to a row.
    reliability = _fmt_pct(s['reliability_pct'])
    rel_colour = INK
    if s['reliability_pct'] is not None:
        rel_colour = GOOD if s['reliability_pct'] >= 99 else (
            WARNING if s['reliability_pct'] >= 95 else CRITICAL)
    tiles = (
        _tile_row([
            _tile('Listings held', s['listings_total']),
            _tile('New this month', s['listings_new']),
            _tile('Sold / removed', s['listings_sold']),
        ])
        + _tile_row([
            _tile('Delivered to Facebook', s['deliveries']),
            _tile('Gumtree checks', s['checks']),
            _tile('Check reliability', reliability, rel_colour),
        ])
        + _tile_row([
            _tile('Checks failed', s['checks_failed'], CRITICAL if s['checks_failed'] else INK),
            _tile('Checks with no ads', s['zero_ad_days'], WARNING if s['zero_ad_days'] else INK),
            _tile('Delivery failures', s['failures'], CRITICAL if s['failures'] else INK),
        ])
    )

    # Dealers at a glance. Seven columns, not every figure: at 640px a wider
    # table is unreadable on a phone, and the full breakdown is in the cards
    # below. Alignment uses the align attribute rather than inline CSS — it is
    # universally supported in email and keeps the row small, which is what
    # decides whether a 60-dealer month stays under Gmail's clipping limit.
    th = (f"{FONT_D};font-size:11px;letter-spacing:.04em;text-transform:uppercase;color:{INK_SOFT};"
          f"padding:8px 10px;border-bottom:2px solid {LINE}")
    glance = (
        f"<tr><th align='left' style=\"{th}\">Dealer</th>"
        f"<th align='left' style=\"{th}\">Status</th>"
        f"<th align='right' style=\"{th}\">Held</th>"
        f"<th align='right' style=\"{th}\">New</th>"
        f"<th align='right' style=\"{th}\">Sold</th>"
        f"<th align='right' style=\"{th}\">Delivered</th>"
        f"<th align='right' style=\"{th}\">Checks</th></tr>"
    )
    td = f"{FONT_D};font-size:13px;padding:9px 10px;border-bottom:1px solid {LINE}"
    for i, r in enumerate(report['dealers']):
        g, l = r['gumtree'], r['listings']
        label, icon, colour = _dealer_status(r)
        bg = '#ffffff' if i % 2 == 0 else '#fafcfe'
        glance += (
            f"<tr bgcolor='{bg}' style='color:{INK}'>"
            f"<td style=\"{td}\"><b>{_esc(r['dealer'])}</b></td>"
            f"<td nowrap style=\"{td}\"><span style='color:{colour}'>{icon}</span>"
            f"&nbsp;<span style='font-size:12px'>{_esc(label)}</span></td>"
            f"<td align='right' style=\"{td}\">{_esc(l['total'])}</td>"
            f"<td align='right' style=\"{td}\">{_esc(l['new'])}</td>"
            f"<td align='right' style=\"{td}\">{_esc(l['sold'])}</td>"
            f"<td align='right' style=\"{td}\">{_esc(r['deliveries']['total'])}</td>"
            f"<td align='right' style=\"{td}\">{_esc(g['checks'])}</td>"
            f"</tr>"
        )
    glance_block = (
        f"<tr><td style='padding:4px 20px 8px'>"
        f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        f"style='background:#ffffff;border:1px solid {LINE};border-radius:8px'>{glance}</table>"
        f"</td></tr>"
    )

    # Detail cards. Every dealer appears in the glance table above, but a card
    # for each would push a 60-dealer month past Gmail's 102 KB clipping limit
    # (it shows "[Message clipped]" and hides the rest), so cards go only to
    # dealers with something to report. A clean month needs no card.
    flagged = [r for r in report['dealers'] if _dealer_status(r)[0] != 'Healthy']
    max_detail = max(1, int(getattr(settings, 'MONTHLY_REPORT_MAX_DETAIL', 25)))
    # Two limits, whichever bites first: a plain count, and a byte budget so the
    # email stays under the clipping limit no matter how many dealers exist.
    # Worst case is every dealer flagged, which a fixed count alone cannot cover.
    budget = max(0, _clip_limit_bytes() - len(banner) - len(tiles) - len(glance_block) - _SHELL_BYTES)
    shown, spent = [], 0
    for r in flagged[:max_detail]:
        card = _dealer_card(r)
        if shown and spent + len(card) > budget:
            break
        shown.append((r, card))
        spent += len(card)
    clean_count = len(report['dealers']) - len(flagged)
    hidden_count = len(flagged) - len(shown)

    notes = []
    if clean_count:
        notes.append(f"{clean_count} dealer{'s' if clean_count != 1 else ''} had a clean month "
                     f"and {'are' if clean_count != 1 else 'is'} listed in the table above only.")
    if hidden_count:
        notes.append(f"{hidden_count} further dealer{'s' if hidden_count != 1 else ''} "
                     f"need attention but {'are' if hidden_count != 1 else 'is'} not shown "
                     f"individually, to keep this email within email-client size limits.")
    if not shown:
        notes.insert(0, 'Every dealer had a clean month — no issues to report.')
    detail = ''
    if notes:
        detail += (
            f"<tr><td style='padding:0 20px 12px'>"
            f"<div style=\"{FONT};font-size:12px;color:{INK_SOFT};line-height:1.6;"
            f"background:#ffffff;border:1px solid {LINE};border-radius:8px;padding:11px 14px\">"
            + ' '.join(_esc(n) for n in notes) + "</div></td></tr>"
        )

    for _r, card in shown:
        detail += card

    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>AutoRelister monthly report — {period}</title></head>"
        f"<body style='margin:0;padding:0;background:{SURFACE}'>"
        f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        f"style='background:{SURFACE}'><tr><td align='center' style='padding:24px 10px'>"
        f"<table role='presentation' width='640' cellpadding='0' cellspacing='0' "
        f"style='width:640px;max-width:100%;background:{SURFACE};border:1px solid {LINE};"
        f"border-radius:10px;overflow:hidden'>"
        # header band
        f"<tr><td style='background:{HEADER_BG};padding:22px 26px'>"
        f"<div style=\"{FONT};font-size:19px;font-weight:600;color:#ffffff;line-height:1.3\">"
        f"AutoRelister monthly report</div>"
        f"<div style=\"{FONT};font-size:13px;color:#9fb3c8;padding-top:3px\">"
        f"{period} &middot; {_esc(s['dealers'])} dealers &middot; Perth time</div>"
        f"</td></tr>"
        f"{banner}"
        + _section('Overall')
        + tiles
        + _section('Dealers at a glance')
        + glance_block
        + _section('Dealer detail')
        + detail
        # footer
        + f"<tr><td style='padding:4px 26px 22px'>"
          f"<div style=\"{FONT};font-size:12px;color:{INK_FAINT};line-height:1.6;"
          f"border-top:1px solid {LINE};padding-top:12px\">"
          f"Figures cover the whole of {period}. Per-listing price changes are not included: "
          f"no price history is stored, so &ldquo;updated&rdquo; counts any change to a listing, "
          f"not price alone.<br>Generated {_esc(_fmt_dt(timezone.now()))}."
          f"</div></td></tr>"
        + "</table></td></tr></table></body></html>"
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
