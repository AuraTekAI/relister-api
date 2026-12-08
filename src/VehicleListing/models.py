from django.db import models
from accounts.models import User
from decimal import Decimal

class ListingUrl(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    url = models.URLField(null=True,blank=True)
    listing_id = models.CharField(max_length=255,null=True,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    status = models.CharField(max_length=255, null=True)
    error_message = models.TextField(null=True)
    def __str__(self):
        return f"{self.url}"
    
class FacebookUserCredentials(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    session_cookie = models.JSONField(null=True,blank=True,default=dict)
    status = models.BooleanField(default=False)
    status_reminder = models.BooleanField(default=False)
    retry_count = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

class GumtreeProfileListing(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    url = models.URLField(null=True,blank=True)
    total_listings = models.IntegerField(null=True,blank=True)
    processed_listings = models.IntegerField(null=True,blank=True)
    status = models.CharField(max_length=255, null=True,blank=True)
    profile_id = models.CharField(max_length=255, null=True,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self):
        return f"{self.url}"


class GumtreeSyncRun(models.Model):
    """
    Append-only log of each Gumtree profile sync attempt (cron, on-approval, or
    manual).

    GumtreeProfileListing is a single MUTABLE row overwritten on every run, so it
    cannot answer "did the LAST sync succeed, and which ad ids did Gumtree return?"
    Worse, on a failed/empty profile fetch the old code wrote nothing at all. This
    model preserves per-run history so dealer diagnostics can:
    - tell a FAILED fetch (e.g. ZenRows HTTP 402) apart from a genuinely EMPTY
      profile — a failed run's zero ads is NEVER read as "no ads exist", and
    - reconcile the last known Gumtree ad set against the database WITHOUT
      re-hitting Gumtree on every diagnostics call.

    Mirrors the append-only FBVerificationEvent pattern.
    """
    OUTCOME_CHOICES = [
        ('success', 'Succeeded — ads returned'),
        ('empty', 'Succeeded — profile has no ads'),
        ('failed', 'Fetch failed (ZenRows/network/parse error)'),
    ]
    SOURCE_CHOICES = [
        ('cron', 'Scheduled cron'),
        ('approval', 'First sync on approval'),
        ('manual', 'Manual / admin-triggered'),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='gumtree_sync_runs')
    # The profile this run was for (SET_NULL so pruning a profile keeps the history).
    profile = models.ForeignKey(
        GumtreeProfileListing, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sync_runs'
    )
    seller_profile_id = models.CharField(max_length=255, null=True, blank=True)
    outcome = models.CharField(max_length=20, choices=OUTCOME_CHOICES)
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='cron')
    # Number of ads Gumtree returned for the profile (0 on empty/failed).
    fetched_count = models.IntegerField(default=0)
    # The exact Gumtree ad ids (list_id) returned by this run. Empty on a failed
    # run — callers MUST NOT read an empty list on outcome='failed' as "no ads".
    returned_list_ids = models.JSONField(default=list, blank=True)
    # HTTP status / error text when outcome='failed' (e.g. 402 = ZenRows quota).
    http_status = models.IntegerField(null=True, blank=True)
    error_detail = models.CharField(max_length=500, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['user', 'outcome', 'created_at']),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user_id} gumtree sync {self.outcome} ({self.fetched_count}) @ {self.created_at:%Y-%m-%d %H:%M}"


class CustomDomainProfileListing(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    url = models.URLField(null=True,blank=True)
    domain = models.CharField(max_length=255, null=True,blank=True)
    total_listings = models.IntegerField(null=True,blank=True)
    processed_listings = models.IntegerField(null=True,blank=True)
    status = models.CharField(max_length=255, null=True,blank=True)
    profile_id = models.CharField(max_length=255, null=True,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self):
        return f"{self.url}"

class FacebookProfileListing(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    url = models.URLField(null=True,blank=True)
    total_listings = models.IntegerField(null=True,blank=True)
    processed_listings = models.IntegerField(null=True,blank=True)
    status = models.CharField(max_length=255, null=True)
    profile_id = models.CharField(max_length=255, null=True,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.url}"

class Vehicle(models.Model):
    """The physical vehicle — canonical owner of the spec attributes
    (vin/make/model/year/variant/body/fuel/transmission/color/mileage).

    One Vehicle can be referenced by MANY VehicleListing rows (the same car
    re-scraped from Gumtree and a dealer's own site, or relisted under a new
    source ad id). Rows are created/linked/updated exclusively through
    vehicle_sync.sync_vehicle_for_listing() so spec data always has a single
    source of truth; VehicleListing keeps denormalized copies of these fields
    only as a scrape snapshot (see the note on VehicleListing below).
    """
    vin = models.CharField(max_length=17, null=True, blank=True)
    make = models.CharField(max_length=100, null=True, blank=True)
    model = models.CharField(max_length=100, null=True, blank=True)
    year = models.CharField(max_length=255, null=True, blank=True)
    mileage = models.IntegerField(null=True, blank=True)
    transmission = models.CharField(max_length=255, null=True, blank=True)
    fuel_type = models.CharField(max_length=255, null=True, blank=True)
    body_type = models.CharField(max_length=255, null=True, blank=True)
    color = models.CharField(max_length=255, null=True, blank=True)
    variant = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'VehicleListing_vehicle'
        # Moved here from VehicleListing when its duplicated spec columns were
        # dropped (migration 0056): duplicate_matching / vehicle_sync now match
        # by VIN and make/model/year THROUGH the listing→vehicle join, and the
        # storefront search filters hit these columns too.
        indexes = [
            models.Index(fields=['vin'], name='vehicle_vin_idx'),
            models.Index(fields=['make', 'model', 'year'], name='vehicle_mmy_idx'),
        ]

    def __str__(self):
        return f"{self.year} {self.make} {self.model}"


def _vehicle_spec_property(field):
    """Read-only delegate: `listing.<field>` reads `listing.vehicle.<field>`.

    The identically-named columns that used to sit on VehicleListing were
    dropped in migration 0056 — Vehicle is the ONLY place spec data lives, so a
    stale local copy can no longer exist. These delegates keep every existing
    READ site (logging, __str__, admin list_display, the scrapers' change
    detection) working unchanged. There is deliberately no setter: writes must
    go through vehicle_sync.sync_vehicle_for_listing(listing, spec), and any
    leftover `listing.make = ...` assignment fails loudly instead of silently
    diverging from the canonical row.
    """
    def getter(self):
        if self.vehicle_id is None:
            return None
        return getattr(self.vehicle, field)
    getter.__name__ = field
    return property(getter)

class VehicleListing(models.Model):
    """One marketplace representation (a Gumtree ad, a dealer-site stock page)
    of a physical Vehicle.

    Spec attributes (make/model/year/...) are OWNED by the linked `vehicle`
    row and live ONLY there — the duplicated columns this table used to carry
    were dropped in migration 0056. `listing.make` etc. still read naturally
    via the read-only delegates declared below (see _vehicle_spec_property);
    writes go exclusively through vehicle_sync.sync_vehicle_for_listing().
    Fields kept here (price, description, images, location, condition,
    exterior/interior_colour, mileage_unavailable, ...) describe the AD or the
    scrape, not the car.
    """
    # Plain class constants (no schema impact) so every reader of `status`
    # agrees on the sale-state strings utils.mark_listing_sold() writes —
    # used by price_estimation.py and vehicle_export.py.
    STATUS_SOLD = 'sold'
    STATUS_WITHDRAWN = ('deleted', 'failed_deletion')

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    # SET_NULL (not CASCADE): a Vehicle row is bookkeeping — deleting one must
    # never destroy the dealer's listing rows, their images or relist history.
    vehicle = models.ForeignKey(
        Vehicle, on_delete=models.SET_NULL, null=True, blank=True, related_name='listings'
    )
    gumtree_url = models.ForeignKey(ListingUrl, on_delete=models.CASCADE,null=True,blank=True)
    gumtree_profile = models.ForeignKey(GumtreeProfileListing, on_delete=models.CASCADE,null=True,blank=True)
    facebook_profile = models.ForeignKey(FacebookProfileListing, on_delete=models.CASCADE,null=True,blank=True)
    custom_domain_url = models.ForeignKey(ListingUrl, on_delete=models.CASCADE,null=True,blank=True,related_name='custom_domain_vehicle_listings')
    custom_domain_profile = models.ForeignKey(CustomDomainProfileListing, on_delete=models.CASCADE,null=True,blank=True)
    
    list_id = models.CharField(max_length=255)
    # Spec attributes — read-only delegates to the canonical Vehicle row (the
    # duplicated columns were dropped in migration 0056; see
    # _vehicle_spec_property above for why there is no setter).
    year = _vehicle_spec_property('year')
    body_type = _vehicle_spec_property('body_type')
    fuel_type = _vehicle_spec_property('fuel_type')
    color = _vehicle_spec_property('color')
    variant = _vehicle_spec_property('variant')
    make = _vehicle_spec_property('make')
    model = _vehicle_spec_property('model')
    mileage = _vehicle_spec_property('mileage')
    transmission = _vehicle_spec_property('transmission')
    vin = _vehicle_spec_property('vin')
    price = models.CharField(max_length=255,null=True,blank=True)
    # Dealer stock number as advertised on the source listing. Kept here (not on
    # Vehicle) because it identifies the AD/inventory entry, like list_id and url,
    # not the physical car's spec. Gumtree dealers expose it as a detail attribute
    # but it is optional there, so listings without one store "1" — the column is
    # never blank, which is why it's a non-null CharField with default "1"
    # (alphanumeric stock codes like "A1234" are common, so not an integer).
    stock_number = models.CharField(max_length=255, default='1')
    # True when a custom-domain scrape could not determine a usable odometer
    # (missing or 0). Mileage is the tie-breaker the extension uses to tell
    # apart several cars that share a title; this flag marks the rows where
    # that signal isn't available so they aren't treated as distinguishable.
    # Gumtree rows always carry a parsed odometer (the scrape drops a listing
    # rather than store it blank), so this stays False for them.
    mileage_unavailable = models.BooleanField(default=False)
    exterior_colour = models.CharField(max_length=255,null=True,blank=True)
    interior_colour = models.CharField(max_length=255,null=True,blank=True)
    description = models.TextField(null=True,blank=True)
    condition = models.CharField(max_length=255,null=True,blank=True)
    images = models.JSONField(null=True,blank=True)  # Store image URLs as JSON
    location = models.CharField(max_length=255,null=True,blank=True)
    url = models.URLField(null=True,blank=True)
    seller_profile_id = models.CharField(max_length=255,null=True,blank=True)
    # Facebook Marketplace listing ID — captured by the browser extension after publish,
    # used for targeted deletes (replaces fragile title-search deletes). Overwritten on each call.
    facebook_listing_id = models.CharField(max_length=128, null=True, blank=True)
    # Photos the extension actually attached to the Facebook listing at publish
    # time (sent with facebook_listing_id). Null = published by an extension
    # build that did not report it. Recorded for reference only — nothing alerts
    # on it, because a slow upload can legitimately attach fewer photos than we
    # hold and the listing is still valid.
    facebook_photo_count = models.IntegerField(null=True, blank=True)
    status = models.CharField(max_length=255, null=True)
    is_relist = models.BooleanField(default=False)
    is_changed = models.BooleanField(default=False)     # True when an existing listing's data was updated by the scraper
    is_listed = models.BooleanField(default=False)      # True once listing has been counted (prevent double-count)
    # True after Stripe metered overage for this listing was invoiced & recorded (idempotency).
    stripe_overage_reported = models.BooleanField(default=False)
    relist_count = models.IntegerField(default=0)       # how many times this specific listing has been relisted
    # Set together with status="sold" by mark_listing_sold() — when the listing was
    # last detected as removed/sold. Cleared (None) if it's ever reactivated or republished.
    sold_at = models.DateTimeField(null=True, blank=True)
    rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('2.00'))
    retry_count = models.IntegerField(default=0)
    listed_on = models.DateTimeField(null=True,blank=True)
    has_images=models.BooleanField(default=False)
    sales = models.BooleanField(default=False)
    total_view_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Guard against race-condition duplicates from concurrent background
        # scrapes (an initial POST overlapping with a cron-triggered re-scrape,
        # or rapid repeated POSTs). The orchestrator wraps create in
        # transaction.atomic and treats IntegrityError on this constraint as
        # "another thread won the race" — see custom_domain_scraper.py.
        unique_together = [("user", "list_id", "seller_profile_id")]
        # duplicate_matching.find_existing_vehicle()'s lookups now join through
        # `vehicle` — the supporting indexes live on Vehicle (vehicle_vin_idx /
        # vehicle_mmy_idx) since migration 0056 dropped the duplicated spec
        # columns this table used to index.

    def __str__(self):
        return f"{self.year} {self.make} {self.model}"
class FacebookListing(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    listing = models.ForeignKey(VehicleListing, on_delete=models.CASCADE)
    status = models.CharField(max_length=255, null=True)
    error_message = models.TextField(null=True,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self):
        return f"{self.listing.make} {self.listing.model}"
    
class RelistingFacebooklisting(models.Model):
    listing = models.ForeignKey(VehicleListing, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    relisting_date=models.DateTimeField(null=True,blank=True)
    status=models.CharField(max_length=255, null=True)
    last_relisting_status = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.listing.make} {self.listing.model}"


class FacebookListingSnapshot(models.Model):
    """
    Latest snapshot of a user's LIVE Facebook Marketplace listings, pushed by the
    browser extension roughly every hour while it is running (gumtree + custom-domain
    modes). One row per (user, fb_listing_id); the whole set for a user is replaced
    on each sync. Powers the admin dashboard: which FB listings exist, how long since
    each was published on Facebook, which backend VehicleListing it matches, whether
    it is aged (older than the relist threshold), and duplicates.
    """
    MODE_CHOICES = [
        ('gumtree', 'Gumtree'),
        ('customdomain', 'Custom Domain'),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='fb_snapshots')
    fb_listing_id = models.CharField(max_length=64)
    fb_url = models.URLField(max_length=500, null=True, blank=True)
    title = models.CharField(max_length=500, null=True, blank=True)
    price = models.CharField(max_length=64, null=True, blank=True)
    # When the CURRENT Facebook listing was published (Facebook's own creationTime).
    fb_published_at = models.DateTimeField(null=True, blank=True)
    days_on_facebook = models.IntegerField(null=True, blank=True)
    # The backend VehicleListing this FB listing is matched to (null if unmatched).
    matched_listing = models.ForeignKey(
        VehicleListing, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='fb_snapshots'
    )
    is_aged = models.BooleanField(default=False)      # older than the relist threshold
    is_duplicate = models.BooleanField(default=False) # part of a same-title duplicate group
    duplicate_count = models.IntegerField(default=1)  # how many FB listings share this title
    mode = models.CharField(max_length=32, choices=MODE_CHOICES, null=True, blank=True)
    synced_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('user', 'fb_listing_id')
        indexes = [
            models.Index(fields=['user', 'synced_at']),
            models.Index(fields=['user', 'is_aged']),
        ]

    def __str__(self):
        return f"{self.user_id}:{self.fb_listing_id} {self.title}"


class UnpublishedListingSnapshot(models.Model):
    """
    Backend VehicleListings that are NOT currently on Facebook, together with the
    EXACT reason the extension skipped or couldn't publish them, pushed by the
    extension alongside the Facebook snapshot. Whole-set replace per user on each
    sync (mirrors FacebookListingSnapshot). Powers the admin dashboard's
    "which listings are not published — and why" view.
    """
    REASON_CHOICES = [
        ('SOLD', 'Sold on source'),
        ('INSUFFICIENT_IMAGES', 'Fewer than 2 images'),
        ('LOCATION_MISSING', 'No dealer location'),
        ('FAILED_HIDDEN', 'Failed repeatedly — hidden'),
        ('FAILED_COOLDOWN', 'In failure cooldown'),
        ('QUOTA_REACHED', 'Daily publish limit reached'),
        ('PENDING', 'Queued — not yet published'),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='unpublished_snapshots')
    # The backend VehicleListing that isn't on Facebook. SET_NULL so a deleted
    # listing doesn't drop the (already stale-by-next-sync) snapshot row mid-cycle.
    listing = models.ForeignKey(
        VehicleListing, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='unpublished_snapshots'
    )
    title = models.CharField(max_length=500, null=True, blank=True)
    price = models.CharField(max_length=64, null=True, blank=True)
    images_count = models.IntegerField(default=0)
    # Machine reason code (see REASON_CHOICES) + a human-readable detail string.
    reason = models.CharField(max_length=40, choices=REASON_CHOICES, null=True, blank=True)
    reason_detail = models.CharField(max_length=255, null=True, blank=True)
    mode = models.CharField(max_length=32, choices=FacebookListingSnapshot.MODE_CHOICES, null=True, blank=True)
    synced_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=['user', 'synced_at']),
            models.Index(fields=['user', 'reason']),
        ]

    def __str__(self):
        return f"{self.user_id}:{self.listing_id} {self.title} ({self.reason})"


class ExtensionSyncStatus(models.Model):
    """
    One row per dealer, upserted by the extension on EVERY sync — including when
    Facebook can't be loaded (verification wall, not logged in, rate limited).
    This is what makes a dealer appear on the admin dashboard even when they have
    zero Facebook listings, so operators can see WHICH dealers are broken and why.
    """
    STATUS_CHOICES = [
        ('ok', 'OK'),
        ('verification_required', 'Facebook verification required'),
        ('fb_error', 'Facebook load error'),
        ('rate_limited', 'Rate limited'),
        ('no_facebook', 'Not logged in to Facebook'),
    ]
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='ext_sync_status')
    mode = models.CharField(max_length=32, choices=FacebookListingSnapshot.MODE_CHOICES, null=True, blank=True)
    status = models.CharField(max_length=40, choices=STATUS_CHOICES, default='ok')
    status_detail = models.CharField(max_length=255, null=True, blank=True)
    fb_count = models.IntegerField(default=0)
    unpublished_count = models.IntegerField(default=0)
    extension_version = models.CharField(max_length=32, null=True, blank=True)
    synced_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['status', 'synced_at'])]

    def __str__(self):
        return f"{self.user_id} {self.status} @ {self.synced_at:%Y-%m-%d %H:%M}"


class FBVerificationEvent(models.Model):
    """
    Audit trail of Facebook verification wall detections and clearances.

    When the extension detects that Facebook is requiring account verification,
    it immediately POSTs to the backend, creating a 'detected' event. When
    verification is cleared (by successful publish or user action), a 'cleared'
    event is recorded. This enables:
    - Admin visibility: "which dealers are blocked and for how long?"
    - Metrics: "how often do verification walls appear?"
    - Audit trail: when and why was each dealer blocked/unblocked

    The companion ExtensionSyncStatus.status='verification_required' is the
    real-time state; this model is the event log.
    """
    STATUS_CHOICES = [
        ('detected', 'Verification wall detected'),
        ('cleared', 'Verification wall cleared'),
    ]
    WALL_TYPE_CHOICES = [
        ('checkpoint', 'Checkpoint'),
        ('confirm', 'Email/Phone confirmation'),
        ('disabled', 'Account disabled/restricted'),
        ('id_verify', 'Identity verification'),
        ('unknown', 'Unknown wall type'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='fb_verification_events')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    wall_type = models.CharField(max_length=40, choices=WALL_TYPE_CHOICES, null=True, blank=True)
    # Free-text reason from the extension (e.g. for eligibility-based blocks that aren't wall detections)
    reason = models.CharField(max_length=255, null=True, blank=True)
    # Timestamp when the wall was detected (set by extension)
    detected_at = models.DateTimeField()
    # Backend-side timestamp
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['user', 'status', 'created_at']),
            models.Index(fields=['status', 'created_at']),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user_id} {self.status} ({self.wall_type}) @ {self.created_at:%Y-%m-%d %H:%M}"


class Invoice(models.Model):
    STATUS_CHOICES = [
        ('paid', 'Paid'),
        ('unpaid', 'Unpaid'),
        ('overdue', 'Overdue'),
    ]

    # Sequential invoice number, e.g. INV-2025-0001
    invoice_number = models.CharField(max_length=50, unique=True, null=True, blank=True)
    # Legacy field kept for backward compatibility with old invoice records
    invoice_id = models.CharField(max_length=100, unique=True, null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='invoices')
    # FK to payments.Subscription — set via string reference to avoid circular imports
    subscription = models.ForeignKey(
        'payments.Subscription',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='billing_invoices',
    )
    billing_period_start = models.DateTimeField(null=True, blank=True)
    billing_period_end = models.DateTimeField(null=True, blank=True)

    # Snapshots at billing time (plan may change later)
    plan_name = models.CharField(max_length=100, blank=True, default='')
    base_plan_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    included_listings = models.IntegerField(default=0)
    relist_cycles = models.IntegerField(default=4)

    # Overage
    overage_listings = models.IntegerField(default=0)
    overage_rate = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    overage_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    # Discount
    discount_code = models.ForeignKey(
        'payments.DiscountCode',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='billing_invoices',
    )
    # Snapshot of the discount code string at billing time — preserved even if DiscountCode is deleted
    discount_code_str = models.CharField(max_length=50, blank=True, default='')
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    # Totals
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    gst_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    # Legacy details field kept for old invoice records
    details = models.TextField(null=True, blank=True)

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='unpaid')
    stripe_invoice_id = models.CharField(max_length=255, blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.invoice_number or self.invoice_id}"


class HostedImage(models.Model):
    """
    One physical photo, permanently stored in our own S3 bucket in three WebP
    sizes, keyed by the sha256 of the originally-downloaded bytes. Content-hash
    keying means the same photo — e.g. a relisted car whose Gumtree/dealer CDN
    URL rotated but the pixels didn't, or a stock photo reused across listings —
    is only ever downloaded, converted and uploaded once, no matter how many
    VehicleListingImage rows end up pointing at it.
    """
    STATUS_PENDING = 'pending'
    STATUS_READY = 'ready'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_READY, 'Ready'),
        (STATUS_FAILED, 'Failed'),
    ]

    content_hash = models.CharField(max_length=64, unique=True, db_index=True)
    # First source URL this content was ever seen at — kept for audit/debugging only.
    source_url = models.URLField(max_length=1000, null=True, blank=True)
    thumbnail_image = models.CharField(max_length=512, blank=True, default='')
    medium_image = models.CharField(max_length=512, blank=True, default='')
    large_image = models.CharField(max_length=512, blank=True, default='')
    # FB-safe JPEG rendition (same max width as `large`) that the Chrome
    # extension re-uploads to Facebook Marketplace, which rejects WebP. Blank
    # for images processed before this variant existed — the extension
    # serializer falls back to the image proxy for those until backfilled
    # (manage.py backfill_upload_variants).
    upload_image = models.CharField(max_length=512, blank=True, default='')
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    file_size_bytes = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.content_hash

    def url_for(self, size):
        """Public URL (CloudFront if configured, else direct S3) for one of
        'thumbnail' / 'medium' / 'large'. Deferred import to avoid a
        models <-> image_pipeline circular import."""
        from .image_pipeline import public_url_for
        key = {
            'thumbnail': self.thumbnail_image,
            'medium': self.medium_image,
            'large': self.large_image,
        }.get(size)
        return public_url_for(key)

    def upload_url(self):
        """Public URL for the FB-safe JPEG upload variant, or None if this image
        predates that variant (and hasn't been backfilled yet)."""
        from .image_pipeline import public_url_for
        return public_url_for(self.upload_image) if self.upload_image else None


class VehicleListingImage(models.Model):
    """
    Ordered slot for one of a listing's photos, tracking ingestion from the raw
    scraped source_url through to the shared HostedImage it resolves to.
    One row per (listing, source_url) so a relist that reports the same source
    URL again is a no-op here — sync_listing_images() (see image_pipeline.py)
    only creates rows for URLs it hasn't seen before on this listing, which is
    what guarantees an unchanged photo is never re-downloaded or re-enqueued.
    """
    STATUS_PENDING = 'pending'
    # Claimed by ensure_listing_image_ingest(): a Celery task has been enqueued
    # for this slot but hasn't started (or is between retry attempts). Distinct
    # from 'pending' so the lazy publish-time trigger is idempotent — repeated
    # polls of the images-status endpoint never enqueue the same slot twice.
    STATUS_QUEUED = 'queued'
    STATUS_PROCESSING = 'processing'
    STATUS_READY = 'ready'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_QUEUED, 'Queued'),
        (STATUS_PROCESSING, 'Processing'),
        (STATUS_READY, 'Ready'),
        (STATUS_FAILED, 'Failed'),
    ]

    listing = models.ForeignKey(VehicleListing, on_delete=models.CASCADE, related_name='image_slots')
    source_url = models.URLField(max_length=1000)
    position = models.PositiveIntegerField(default=0)
    hosted_image = models.ForeignKey(
        HostedImage, on_delete=models.SET_NULL, null=True, blank=True, related_name='listing_links'
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    error_message = models.TextField(null=True, blank=True)
    retry_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('listing', 'source_url')]
        ordering = ['position']
        indexes = [
            models.Index(fields=['listing', 'position'], name='vl_vli_listing_position_idx'),
            models.Index(fields=['status'], name='vl_vli_status_idx'),
        ]

    def __str__(self):
        return f"{self.listing_id}:{self.position} ({self.status})"


class PublishFailure(models.Model):
    """Server-side failed-publish history for one (dealer, listing) pair.

    The browser extension used to keep this ONLY in chrome.storage.local, so a
    "Retry now", a manual publish, an admin republish, a reinstall or a second
    computer silently reset the count and the hold never stuck. This row is the
    source of truth now: every genuine failed attempt (including the Facebook
    tab being closed mid-publish) increments `fail_count`; nothing resets it
    except a confirmed successful publish (row deleted).

    Hold rule (decided by the extension from these fields, mirrored by
    `is_held`): `fail_count >= HOLD_THRESHOLD` (2), or `unknown_outcome` (the
    form may have been submitted but Facebook could not be read — never
    auto-retried, a duplicate would be worse than a missing ad).
    """
    HOLD_THRESHOLD = 2

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='publish_failures')
    listing = models.ForeignKey(VehicleListing, on_delete=models.CASCADE, related_name='publish_failures')
    fail_count = models.PositiveIntegerField(default=0)
    last_fail_at = models.DateTimeField()
    unknown_outcome = models.BooleanField(default=False)
    # Human-readable cause of the LAST failure (e.g. "the model 'Forester' could
    # not be filled on Facebook's form"). Logging / admin display only.
    reason = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('user', 'listing')]
        indexes = [
            models.Index(fields=['user', 'last_fail_at'], name='vl_pubfail_user_last_idx'),
        ]

    @property
    def is_held(self):
        return self.unknown_outcome or self.fail_count >= self.HOLD_THRESHOLD

    def __str__(self):
        return f"listing {self.listing_id}: {self.fail_count} fail(s){' (unknown outcome)' if self.unknown_outcome else ''}"
