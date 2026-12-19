from relister.celery import CustomExceptionHandler
from celery import shared_task
# from VehicleListing.facebook_listing import create_marketplace_listing,verify_facebook_listing_images_upload, perform_search_and_extract_listings, find_and_delete_duplicate_listing_sync, search_facebook_listing_sync, search_facebook_listing_sync, find_and_delete_duplicate_listing_sync
from VehicleListing.models import VehicleListing, GumtreeProfileListing, FacebookProfileListing, RelistingFacebooklisting, Invoice, CustomDomainProfileListing, VehicleListingImage, HostedImage
# FacebookUserCredentials import commented out — Facebook automation disabled
# from .models import FacebookUserCredentials
from datetime import timedelta
from django.utils import timezone
# from VehicleListing.facebook_listing import get_facebook_profile_listings
# from VehicleListing.facebook_listing import perform_search_and_delete
from VehicleListing.gumtree_scraper import get_gumtree_listings,extract_seller_id
from VehicleListing.custom_domain_scraper import get_custom_domain_listings
from VehicleListing.custom_domain_adapters import resolve_for_url
# from VehicleListing.views import facebook_profile_listings_thread
# from VehicleListing.views import image_verification
from accounts.models import User
from django.core.mail import EmailMessage
from django.template.loader import render_to_string
from .utils import _clean_log_file, send_user_approval_email
# from .utils import update_credentials_success, handle_retry_or_disable_credentials, create_or_update_relisting_entry, handle_failed_relisting, should_create_listing, should_check_images_upload_status_time, send_missing_listing_notification, send_status_reminder_email
from django.conf import settings
from requests.exceptions import RequestException
from botocore.exceptions import BotoCoreError, ClientError
from .image_pipeline import (
    download_image_bytes,
    content_hash_for,
    get_or_create_ready_hosted_image,
    delete_variants_from_s3,
)
import time
import random
import logging
import os
logger = logging.getLogger('facebook_listing_cronjob')
image_logger = logging.getLogger('vehicle_image_pipeline')

# @shared_task(bind=True, base=CustomExceptionHandler, queue='scheduling_queue')
# def create_pending_facebook_marketplace_listing_task(self):
#     """Create pending Facebook Marketplace listings."""
#
#     pending_listings = list(VehicleListing.objects.filter(status="pending",is_relist=False).select_related("user"))
#     logger.info(f"Found {len(pending_listings)} pending listings for Facebook Marketplace")
#
#     if not pending_listings:
#         logger.info("No pending listings found for Facebook Marketplace")
#         return
#
#     while pending_listings:
#         listing = pending_listings.pop(0)
#         user = listing.user
#
#         try:
#             logger.info(f"Processing pending listing: {user.email} - {listing.year} {listing.make} {listing.model}")
#             time.sleep(random.randint(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME))
#             credentials = FacebookUserCredentials.objects.filter(user=user).first()
#             if not credentials or not credentials.session_cookie or not credentials.status:
#                 if credentials:
#                     credentials.status = False
#                     credentials.save()
#                     send_status_reminder_email(credentials)
#                 logger.info(f"Invalid credentials for {user.email}")
#                 continue
#
#             time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#             if not should_create_listing(user):
#                 logger.info(f"10-minute cooldown for user {user.email}")
#                 pending_listings.append(listing)  # Re-queue for later
#                 continue
#             last_24_hours_time = timezone.now() - timedelta(hours=24)
#             current_user=User.objects.filter(id=user.id).first()
#             logger.info(f"Last facebook listing time: {current_user.last_facebook_listing_time} and last day time: {last_24_hours_time}")
#             # if current_user.last_facebook_listing_time and current_user.last_facebook_listing_time < last_24_hours_time:
#             #     logger.info(f"Resetting daily listing count for user {user.email} and after 24 hours")
#             #     current_user.daily_listing_count = 0
#             #     current_user.save()
#             if current_user.daily_listing_count >= settings.MAX_DAILY_LISTINGS_COUNT:
#                 logger.info(f"Daily listing count limit reached for user {user.email}")
#                 continue
#             result = perform_search_and_extract_listings(f"{listing.year} {listing.make} {listing.model}",listing.price,listing.listed_on, credentials.session_cookie)
#             if result[0] == 1:  # No matching listing found
#                 listing.status= "completed"
#                 listing.save()
#                 continue
#             elif result[0] == 0:
#                 logger.info(f"Failed to lead the page. Netwrok issue or page not found for the user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 logger.info(f"Error: {result[1]}")
#                 handle_retry_or_disable_credentials(credentials, user)
#                 continue
#             elif result[0] == 4:
#                 logger.info(f"Error in perform_search_and_extract_listings: {result[1]}")
#                 if listing.retry_count < MAX_RETRIES_ATTEMPTS:
#                     listing.retry_count += 1
#                     listing.save()
#                 else:
#                     logger.info(f"Max retries reached for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                     logger.info("send notification about listing to user and admin")
#                     send_missing_listing_notification(listing.list_id, listing.year, listing.make, listing.model, listing.listed_on, listing.price, user.email)
#                 continue
#             else:
#                 time.sleep(random.randint(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME))
#                 created, message = create_marketplace_listing(listing, credentials.session_cookie)
#
#                 if created:
#                     update_credentials_success(credentials)
#                     FacebookListing.objects.create(user=user, listing=listing, status="success", error_message=message)
#                     listing.status = "completed"
#                     listing.listed_on = timezone.now()
#                     listing.updated_at = timezone.now()
#                     listing.save()
#                     current_user.last_facebook_listing_time = timezone.now()
#                     current_user.daily_listing_count += 1
#                     current_user.save()
#                     logger.info(f"Created: {user.email} - {listing.year} {listing.make} {listing.model}")
#                     time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#                     image_verification(None,listing)
#                 else:
#                     FacebookListing.objects.create(user=user, listing=listing, status="failed", error_message=message)
#                     listing.status = "failed"
#                     listing.save()
#                     if credentials.retry_count <= MAX_RETRIES_ATTEMPTS:
#                         credentials.retry_count += 1
#                         credentials.save()
#                     else:
#                         credentials.status = False
#                         credentials.save()
#                     logger.info(f"Failed: {user.email} - {listing.year} {listing.make} {listing.model}")
#
#         except Exception as e:
#             logger.exception(f"Error creating listing for {user.email}: {e}")
#             continue
#     logger.info("Completed all pending Facebook listings.")

# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def retry_failed_relistings(self):
#     failed_relistings = list(RelistingFacebooklisting.objects.filter(
#         listing__status="completed",
#         listing__is_relist=True,
#         last_relisting_status=False,
#         status="failed"
#     ))
#     if not failed_relistings:
#         logger.info("No failed relistings found for the user {user.email}")
#         return

#     while failed_relistings:
#         relisting = failed_relistings.pop(0)
#         logger.info(f"Relisting failed for the user {relisting.user.email} and re-listing title {relisting.listing.year} {relisting.listing.make} {relisting.listing.model}")
#         credentials = FacebookUserCredentials.objects.filter(user=relisting.user).first()
#         if not credentials or credentials.session_cookie == {} or not credentials.status:
#             if credentials:
#                 credentials.status = False
#                 credentials.save()
#                 send_status_reminder_email(credentials)
#             logger.warning(f"No valid credentials for user {relisting.user.email}")
#             continue
#         if relisting.user.daily_listing_count >= settings.MAX_DAILY_LISTINGS_COUNT:
#             logger.info(f"Daily listing count limit reached for user {relisting.user.email}")
#             continue
#         if not should_create_listing(relisting.user):
#             logger.info(f"10-minute cooldown for user {relisting.user.email}")
#             failed_relistings.append(relisting)  # Re-queue for later
#             continue

#         time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#         listing_created, message = create_marketplace_listing(relisting.listing, credentials.session_cookie)
#         now = timezone.now()
#         if listing_created:
#             update_credentials_success(credentials)
#             relisting.status = "completed"
#             relisting.listing.has_images = False
#             relisting.listing.retry_count = 0
#             relisting.listing.save()
#             relisting.updated_at = now
#             relisting.last_relisting_status = False
#             relisting.relisting_date = now
#             relisting.save()
#             relisting.user.daily_listing_count += 1 
#             relisting.user.last_facebook_listing_time = now
#             relisting.user.save()
#             logger.info(f"Successfully relisting the failed relisting for the user {relisting.user.email} and re-listing title {relisting.listing.year} {relisting.listing.make} {relisting.listing.model}")
#             time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#             logger.info(f"Checking the images upload status for the relisting {relisting.listing.year} {relisting.listing.make} {relisting.listing.model}")
#             image_verification(relisting,None)
#         else:
#             relisting.status = "failed"
#             relisting.updated_at = now
#             relisting.relisting_date = now
#             relisting.save()
#             logger.error(f"Failed to relisting the failed relisting for the user {relisting.user.email} and re-listing title {relisting.listing.year} {relisting.listing.make} {relisting.listing.model}")
#     logging.info("Completed retrying failed relistings process.")


# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def retry_failed_relistings(self):
#     failed_relistings = list(RelistingFacebooklisting.objects.filter(
#         listing__status="completed",
#         listing__is_relist=True,
#         last_relisting_status=False,
#         status="failed"
#     ))
#     if not failed_relistings:
#         logger.info("No failed relistings found for the user {user.email}")
#         return
#
#     while failed_relistings:
#         relisting = failed_relistings.pop(0)
#         listing=relisting.listing
#         logger.info(f'update the failed relisting{listing.year} {listing.make} {listing.model} status to pending to relist again through pending listing process')
#         listing.listed_on=None
#         listing.status='pending'
#         listing.retry_count=0
#         listing.is_relist=False
#         listing.has_images=False
#         listing.save()
#         logger.info(f"delete failed relisting {relisting.listing.list_id} which later recreate through pending listing process")
#         relisting.delete()
#

# @shared_task(bind=True, base=CustomExceptionHandler, queue='scheduling_queue')
# def relist_facebook_marketplace_listing_task(self):
#     """Relist 7-day-old Facebook Marketplace listings"""
#     logger.info("Relisting 7 days old facebook marketplace listings")
#     current_date = timezone.now().date()
#     seven_days_ago = current_date - timedelta(days=7)
#
#     vehicle_listings = VehicleListing.objects.filter(
#         status="completed", listed_on__date__lte=seven_days_ago, is_relist=False
#     ).order_by("listed_on")
#     relistings = RelistingFacebooklisting.objects.filter(
#         relisting_date__date__lte=seven_days_ago,
#         listing__status="completed",listing__is_relist=True,
#         last_relisting_status=False,
#         status="completed"
#     ).order_by("relisting_date")
#     listings_to_process = list(vehicle_listings) + list(relistings)
#     logger.info(f"Found {len(listings_to_process)} 7 days old listings(completed) for Facebook Marketplace.")
#
#     if not listings_to_process:
#         logger.info("No 7 days old listings(completed) found for Facebook Marketplace.")
#         return
#
#     while listings_to_process:
#         item = listings_to_process.pop(0)
#         if hasattr(item, 'listing'):
#             relisting, listing = item, item.listing
#             user = relisting.user
#             relisting_price = listing.price
#             relisting_date=relisting.relisting_date
#         else:  # VehicleListing
#             relisting = None
#             listing = item
#             user = listing.user
#             relisting_price = listing.price
#             relisting_date=listing.listed_on
#
#         if not should_create_listing(user):
#             logger.info(f"10-minute cooldown for user {relisting.user.email}")
#             listings_to_process.append(item)  # Re-queue for later
#             continue
#
#         logger.info(f"Processing relisting for user {user.email}")
#         time.sleep(random.randint(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME))
#         credentials = FacebookUserCredentials.objects.filter(user=user).first()
#         if not credentials or not credentials.session_cookie or not credentials.status or credentials.session_cookie == {}:
#             if credentials:
#                 credentials.status = False
#                 credentials.save()
#                 send_status_reminder_email(credentials)
#             logger.warning(f"No valid Facebook credentials for user {user.email}")
#             continue
#         logger.info(f"Credentials found for user {user.email}")
#         last_day_time = timezone.now() - timedelta(hours=24)
#         current_user=User.objects.filter(id=user.id).first()
#         logger.info(f"Last facebook listing time: {current_user.last_facebook_listing_time} and last day time: {last_day_time}")
#
#         if current_user.daily_listing_count >= settings.MAX_DAILY_LISTINGS_COUNT:
#             logger.info(f"Daily listing count limit reached for user {user.email}")
#             continue
#         search_query = f"{listing.year} {listing.make} {listing.model}"
#         logger.info(f"Searching and deleting the listing {search_query} and listing price {relisting_price} and relisting date {relisting_date} for the user {user.email}")
#         time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#         response = perform_search_and_delete(search_query,relisting_price, timezone.localtime(relisting_date),credentials.session_cookie)
#
#         if response[0] == 1:  # Deletion successful
#             logger.info(f"Old listing deleted for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#             logger.info(f"Relist the listing for the user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#             time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#             listing_created, message = create_marketplace_listing(listing, credentials.session_cookie)
#
#             if listing_created:
#                 update_credentials_success(credentials)
#                 logger.info(f"Relisting successful for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 current_user.daily_listing_count += 1
#                 current_user.save()
#                 relisting=create_or_update_relisting_entry(listing, user, relisting)
#                 logger.info(f"Relisting created for the user {user.email} and listing title {listing.year} {listing.make} {listing.model} and relisting date {relisting.relisting_date}")
#                 logger.info(f"Relisting created for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#                 image_verification(relisting,None)
#             else:
#                 logger.error(f"Relisting failed for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 handle_failed_relisting(listing, user, relisting)
#         elif response[0] == 0:
#             logger.info(f"Failed to lead the page. Netwrok issue or page not found for the user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#             logger.info(f"Error: {response[1]}")
#             handle_retry_or_disable_credentials(credentials, user)
#         elif response[0] == 6:
#             logger.info(f"Listing not found for the user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#             logger.info(f"Got : Do not found anything")
#             logger.info(f"response [1] : {response[1]}")
#             time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#             listing_created, message = create_marketplace_listing(listing, credentials.session_cookie)
#
#             if listing_created:
#                 update_credentials_success(credentials)
#                 logger.info(f"Relisting successful for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 current_user.daily_listing_count += 1
#                 current_user.save()
#                 relisting=create_or_update_relisting_entry(listing, user, relisting)
#                 logger.info(f"Relisting created for the user {user.email} and listing title {listing.year} {listing.make} {listing.model} and relisting date {relisting.relisting_date}")
#                 logger.info(f"Relisting created for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#                 image_verification(relisting,None)
#             else:
#                 logger.error(f"Relisting failed for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 handle_failed_relisting(listing, user, relisting)
#         else:
#             logger.error(f"Failed to relist the listing for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#             logger.error(f"Error: {response[1]}")
#             if listing.retry_count < MAX_RETRIES_ATTEMPTS:
#                 listing.retry_count += 1
#                 listing.save()
#             else:
#                 logger.info(f"Max retries reached for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 logger.info("send notification about listing to user and admin")
#                 send_missing_listing_notification(listing.list_id, listing.year, listing.make, listing.model, listing.listed_on, listing.price, user.email)
#             #save the logs into the db  for review ---------------------------------------------------
#             #--------------------------------------------------------------------------------
#             #-----------------------------------------------------------------------------------
#
#
# @shared_task(bind=True, base=CustomExceptionHandler, queue='scheduling_queue')
# def create_failed_facebook_marketplace_listing_task(self):
#     """Create failed Facebook Marketplace listings."""
#
#     failed_listings = list(VehicleListing.objects.filter(status="failed",is_relist=False).select_related("user"))
#     logger.info(f"Found {len(failed_listings)} failed listings for Facebook Marketplace")
#     if not failed_listings:
#         logger.info("No failed listings found for Facebook Marketplace")
#         return
#
#     while failed_listings:
#         listing = failed_listings.pop(0)
#         user = listing.user
#
#         try:
#             logger.info(f"Processing failed listing: {user.email} - {listing.year} {listing.make} {listing.model}")
#             time.sleep(random.randint(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME))
#             credentials = FacebookUserCredentials.objects.filter(user=user).first()
#             if not credentials or not credentials.session_cookie or not credentials.status:
#                 if credentials:
#                     credentials.status = False
#                     credentials.save()
#                     send_status_reminder_email(credentials)
#                 logger.info(f"Invalid credentials for {user.email}")
#                 continue
#
#             time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#             if not should_create_listing(user):
#                 logger.info(f"10-minute cooldown for user {user.email}")
#                 failed_listings.append(listing)  # Re-queue for later
#                 continue
#             last_24_hours_time = timezone.now() - timedelta(hours=24)
#             current_user=User.objects.filter(id=user.id).first()
#             logger.info(f"Last facebook listing time: {current_user.last_facebook_listing_time} and last day time: {last_24_hours_time}")
#             if current_user.last_facebook_listing_time and current_user.last_facebook_listing_time < last_24_hours_time:
#                 logger.info(f"Resetting daily listing count for user {user.email} and after 24 hours")
#                 current_user.daily_listing_count = 0
#                 current_user.save()
#             if current_user.daily_listing_count >= settings.MAX_DAILY_LISTINGS_COUNT:
#                 logger.info(f"Daily listing count limit reached for user {user.email}")
#                 continue
#             search_title=f"{listing.year} {listing.make} {listing.model}"
#             search_price = listing.price
#             result = perform_search_and_extract_listings(search_title, search_price,listing.listed_on, credentials.session_cookie)
#             if result[0] == 1:  # No matching listing found
#                 listing.status= "completed"
#                 listing.save()
#                 continue
#             elif result[0] == 0:
#                 logger.info(f"Failed to lead the page. Netwrok issue or page not found for the user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 logger.info(f"Error: {result[1]}")
#                 handle_retry_or_disable_credentials(credentials, user)
#                 continue
#             elif result[0] == 4:
#                 logger.info(f"Error in perform_search_and_extract_listings: {result[1]}")
#                 if listing.retry_count < MAX_RETRIES_ATTEMPTS:
#                     listing.retry_count += 1
#                     listing.save()
#                 else:
#                     logger.info(f"Max retries reached for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                     logger.info("send notification about listing to user and admin")
#                     send_missing_listing_notification(listing.list_id, listing.year, listing.make, listing.model, listing.listed_on, listing.price, user.email)
#                 continue
#             else:
#
#                 logger.info(f"Creating listing for user {user.email} and listing title {listing.year} {listing.make} {listing.model}")
#                 created, message = create_marketplace_listing(listing, credentials.session_cookie)
#
#                 if created:
#                     update_credentials_success(credentials)
#                     FacebookListing.objects.create(user=user, listing=listing, status="success", error_message=message)
#                     listing.status = "completed"
#                     listing.has_images = False
#                     listing.retry_count = 0
#                     listing.listed_on = timezone.now()
#                     listing.updated_at = timezone.now()
#                     listing.save()
#                     current_user.last_facebook_listing_time = timezone.now()
#                     current_user.daily_listing_count += 1
#                     current_user.save()
#                     logger.info(f"Created: {user.email} - {listing.year} {listing.make} {listing.model}")
#                     time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#                     image_verification(None,listing)
#                 else:
#                     FacebookListing.objects.create(user=user, listing=listing, status="failed", error_message=message)
#                     listing.status = "failed"
#                     listing.save()
#                     if credentials.retry_count <= MAX_RETRIES_ATTEMPTS:
#                         credentials.retry_count += 1
#                         credentials.save()
#                     else:
#                         credentials.status = False
#                         credentials.save()
#                     logger.info(f"Failed: {user.email} - {listing.year} {listing.make} {listing.model}")
#
#         except Exception as e:
#             logger.exception(f"Error creating listing for {user.email}: {e}")
#             continue
#
#     logger.info("Completed all pending Facebook listings.")
#
def _on_custom_domain(user):
    """True when this dealer has moved off Gumtree to a custom-domain feed
    (Cars for Sale and the like).

    Their Gumtree profile is dead, so checking it returns 0 ads three times a
    day forever — burning ZenRows credit and leaving a trail of 'empty' runs
    that look like a fault. The GumtreeProfileListing row is deliberately NOT
    deleted: VehicleListing.gumtree_profile cascades, so deleting one dealer's
    row destroys their whole Gumtree listing history and its images."""
    return bool((getattr(user, 'custom_domain_url', '') or '').strip())


def _gumtree_profiles_to_check():
    """GumtreeProfileListing rows that should still be checked.

    Filtered in the query (not skipped mid-loop) so the count fed to
    _gumtree_gap_seconds() reflects the dealers actually being fetched —
    otherwise the batch spreads itself over the wrong number and the gaps
    are too short."""
    profiles = list(GumtreeProfileListing.objects.select_related('user').all())
    keep = [p for p in profiles if not _on_custom_domain(p.user)]
    skipped = len(profiles) - len(keep)
    if skipped:
        logger.info(
            f"Gumtree check: skipping {skipped} dealer(s) moved to a custom domain "
            f"({', '.join(sorted(p.user.email for p in profiles if _on_custom_domain(p.user)))})"
        )
    return keep


def _gumtree_gap_seconds(dealer_count):
    """Random gap between two dealers' Gumtree fetches so a batch is spread over
    about GUMTREE_CHECK_SPREAD_MINUTES (0.5×–1.5× the even share each), instead
    of every dealer being hit within 1–2 minutes. 0 = the old 1–3 s gaps."""
    spread = float(getattr(settings, 'GUMTREE_CHECK_SPREAD_MINUTES', 25) or 0) * 60
    if spread <= 0:
        return random.randint(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME)
    share = spread / max(1, dealer_count)
    return random.uniform(0.5 * share, 1.5 * share)


def _gumtree_retry_delays():
    """Minutes after which a failed fetch is retried, in order (default 15, 60)."""
    out = []
    for v in getattr(settings, 'GUMTREE_FETCH_RETRY_DELAYS_MINUTES', ['15', '60']) or []:
        try:
            m = float(v)
        except (TypeError, ValueError):
            continue
        if m > 0:
            out.append(m)
    return out


def _gumtree_fetch_failed(user, since):
    """True when the fetch recorded for this dealer since `since` FAILED (ZenRows /
    network / parse error). An 'empty' profile is a successful fetch — not retried."""
    from VehicleListing.models import GumtreeSyncRun
    run = GumtreeSyncRun.objects.filter(user=user, created_at__gte=since).order_by('-created_at').first()
    return bool(run and run.outcome == 'failed')


def _schedule_gumtree_retry(profile, attempt):
    """Queue retry number `attempt` (1-based) for a dealer whose fetch just failed.
    attempt 1..len(delays) → the retries; the next one → the extra check before
    the next scheduled run (GUMTREE_FETCH_EXTRA_CHECK_MINUTES); after that, stop.
    Returns the delay in minutes, or None when nothing more is scheduled."""
    delays = _gumtree_retry_delays()
    extra = float(getattr(settings, 'GUMTREE_FETCH_EXTRA_CHECK_MINUTES', 120) or 0)
    if attempt <= len(delays):
        minutes, label = delays[attempt - 1], f"retry {attempt}/{len(delays)}"
    elif attempt == len(delays) + 1 and extra > 0:
        minutes, label = extra, 'extra check before the next scheduled run'
    else:
        logger.error(f"Gumtree fetch for {profile.user.email} still failing after all retries — no more attempts until the next scheduled run.")
        return None
    retry_gumtree_profile_check.apply_async(args=[profile.id, attempt], countdown=minutes * 60)
    logger.warning(f"Gumtree fetch failed for {profile.user.email}: {label} in {minutes:g} min.")
    return minutes


@shared_task(bind=True, base=CustomExceptionHandler,queue='relister_queue')
def check_gumtree_profile_relisting_task(self):
    """Check gumtree profile relisting"""
    logger.info("Checking gumtree profile relisting")
    batch_started_at = timezone.now()  # GumtreeSyncRun rows from this batch are >= this
    gumtree_profile_listings = _gumtree_profiles_to_check()
    if gumtree_profile_listings:
        for gumtree_profile_listing in gumtree_profile_listings:
            time.sleep(_gumtree_gap_seconds(len(gumtree_profile_listings)))
            logger.info(f"Checking gumtree profile relisting for the user {gumtree_profile_listing.user.email}")
            if gumtree_profile_listing.user.is_approved:
                started = timezone.now()
                result, message = get_gumtree_listings(gumtree_profile_listing.url,gumtree_profile_listing.user)
                if result:
                    logger.info(message)
                else:
                    logger.error(message)
                    # A FAILED fetch (not an empty profile) is retried: ~15 min, ~1 h,
                    # then one extra check before the next scheduled run.
                    if _gumtree_fetch_failed(gumtree_profile_listing.user, started):
                        _schedule_gumtree_retry(gumtree_profile_listing, 1)
            else:
                logger.error(f"User is not approved {gumtree_profile_listing.user.email}")
    # Listing-count monitoring (Kaz alert on 0 or a >50% drop vs the previous run).
    # Reads the GumtreeSyncRun rows written above; never raises.
    try:
        from team_alerts.gumtree_listing_monitor import monitor_gumtree_listing_counts
        monitor_gumtree_listing_counts(since=batch_started_at)
    except Exception as monitor_error:
        logger.error(f"Gumtree listing-count monitor failed: {monitor_error}")


@shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
def retry_gumtree_profile_check(self, profile_id, attempt):
    """Retry one dealer's Gumtree fetch after a failure (queued by
    _schedule_gumtree_retry). Records a GumtreeSyncRun like the scheduled run,
    runs the listing-count / failed-fetch monitor on it (so the "failing after
    all retries" alert and the [RESOLVED] come from here too), and queues the
    next retry while it keeps failing."""
    profile = GumtreeProfileListing.objects.filter(id=profile_id).select_related('user').first()
    if profile is None or not profile.user.is_approved:
        logger.warning(f"Gumtree retry {attempt}: profile {profile_id} gone or dealer not approved — skipped.")
        return {'profile_id': profile_id, 'attempt': attempt, 'status': 'skipped'}
    # A retry queued before the dealer moved to a custom domain must not fire
    # afterwards, or the schedule guard would be bypassed for up to ~2 hours.
    if _on_custom_domain(profile.user):
        logger.info(f"Gumtree retry {attempt}: {profile.user.email} moved to a custom domain — skipped.")
        return {'profile_id': profile_id, 'attempt': attempt, 'status': 'skipped_custom_domain'}
    started = timezone.now()
    logger.info(f"Gumtree retry {attempt} for {profile.user.email}")
    result, message = get_gumtree_listings(profile.url, profile.user)
    (logger.info if result else logger.error)(message)
    failed = (not result) and _gumtree_fetch_failed(profile.user, started)
    try:
        from team_alerts.gumtree_listing_monitor import monitor_gumtree_listing_counts
        monitor_gumtree_listing_counts(since=started)
    except Exception as monitor_error:
        logger.error(f"Gumtree listing-count monitor failed: {monitor_error}")
    next_in = _schedule_gumtree_retry(profile, attempt + 1) if failed else None
    return {'profile_id': profile_id, 'attempt': attempt, 'status': 'failed' if failed else 'ok', 'next_in_minutes': next_in}


@shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
def check_custom_domain_profile_relisting_task(self):
    """Check custom-domain profile relisting"""
    logger.info("Checking custom domain profile relisting")
    custom_domain_profile_listings = CustomDomainProfileListing.objects.all()
    if custom_domain_profile_listings:
        for custom_domain_profile_listing in custom_domain_profile_listings:
            time.sleep(random.randint(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME))
            logger.info(
                f"Checking custom domain profile relisting for the user {custom_domain_profile_listing.user.email}"
            )
            result, message = get_custom_domain_listings(
                custom_domain_profile_listing.url, custom_domain_profile_listing.user
            )
            if result:
                logger.info(message)
            else:
                logger.error(message)

# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def check_facebook_profile_relisting_task(self):
#     """Check facebook profile relisting"""
#     logger.info("Checking facebook profile relisting")
#     facebook_profile_listings = FacebookProfileListing.objects.all()
#     if facebook_profile_listings:
#         for facebook_profile_listing_instance in facebook_profile_listings:
#             time.sleep(random.randint(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME))
#             credentials = FacebookUserCredentials.objects.filter(user=facebook_profile_listing_instance.user).first()
#             if credentials and credentials.session_cookie != {} and credentials.status:
#                 success, listings = get_facebook_profile_listings(facebook_profile_listing_instance.url, credentials.session_cookie)
#                 logger.info(f"Success: {success} and listings count: {len(listings)} for the user {facebook_profile_listing_instance.user.email} and profile id: {facebook_profile_listing_instance.profile_id}")
#                 if success:  
#                     facebook_profile_listing_instance.total_listings = len(listings)
#                     facebook_profile_listing_instance.processed_listings = 0
#                     facebook_profile_listing_instance.status = "processing"
#                     facebook_profile_listing_instance.save()
#                     update_credentials_success(credentials)
#                     thread = threading.Thread(target=facebook_profile_listings_thread, args=(listings, credentials, facebook_profile_listing_instance.user, facebook_profile_listing_instance.profile_id, facebook_profile_listing_instance))
#                     thread.start()
#                 else:
#                     if credentials.retry_count < MAX_RETRIES_ATTEMPTS:
#                         credentials.retry_count += 1
#                         credentials.save()
#                         logger.error("Failed to get listings")
#                     else:
#                         credentials.status = False
#                         credentials.save()
#                         logger.error("Failed to get listings")
#             else:
#                 if credentials:
#                     credentials.status = False
#                     credentials.save()
#                     send_status_reminder_email(credentials)
#                 logger.error("No facebook credentials found")

@shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
def send_user_approval_email_task(self, user_id):
    """Send the "you're approved" email off the request thread.

    Previously accounts/views.py (UserListview.update) and accounts/admin.py
    called send_user_approval_email(user) synchronously, right on the PATCH
    /api/users/<id>/ request that flips is_approved False->True. That
    function's email.send() goes through relister.email_backend's
    FlashpostEmailBackend, which makes a blocking HTTPS call to the Flashpost
    API with up to a 15s timeout (email_backend.py REQUEST_TIMEOUT) — longer
    than the admin webapp's 10s axios timeout. Any slowness on that call (cold
    connection, provider latency) made the client abort with an empty-response
    timeout error even though is_approved=True had already been committed to
    the DB moments earlier in the same request. A second click then "worked"
    only because the already-approved user no longer re-enters this branch.
    Routing the send through Celery (matching profile_listings_for_approved_users
    below) removes it from the request/response cycle entirely.
    """
    user_instance = User.objects.filter(id=user_id).first()
    if not user_instance:
        return "No user found for the given ID while sending approval email."
    send_user_approval_email(user_instance)


@shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
def profile_listings_for_approved_users(self, user_id):
    user_instance = User.objects.filter(id=user_id).first()

    if not user_instance:
        return "No user found for the given ID while processing approved users."
    logger.info(f" Starting profile listing processing for approved user (ID: {user_id})")

    results = []

    try:
        if user_instance.gumtree_dealarship_url:
            gumtree_profile_url = user_instance.gumtree_dealarship_url
            seller_id = extract_seller_id(gumtree_profile_url)

            if not seller_id or not seller_id.isdigit():
                logger.warning("Invalid seller ID extracted from Gumtree profile URL.")
                results.append("Gumtree: Invalid seller ID")
            elif GumtreeProfileListing.objects.filter(url=gumtree_profile_url, user=user_instance, profile_id=seller_id).exists():
                logger.info("Gumtree profile URL has already been processed for this user.")
                results.append("Gumtree: already processed")
            else:
                success, message = get_gumtree_listings(gumtree_profile_url, user_instance, source='approval')
                if success:
                    logger.info("Successfully retrieved and scheduled Gumtree listings.")
                else:
                    logger.error(f"Gumtree listings fetch failed: {message}")
                results.append(f"Gumtree: {message}")

        if user_instance.facebook_dealership_url:
            facebook_profile_url = user_instance.facebook_dealership_url
            seller_id = extract_seller_id(facebook_profile_url)

            if not seller_id or not seller_id.isdigit():
                logger.warning("Invalid seller ID from Facebook profile URL.")
                results.append("Facebook: Invalid seller ID")
            elif FacebookProfileListing.objects.filter(url=facebook_profile_url, user=user_instance, profile_id=seller_id).exists():
                logger.info("Facebook profile URL already processed for this user.")
                results.append("Facebook: already processed")
            else:
                # Record created for stats and listing count tracking.
                # Facebook automation (actual posting) is disabled — record is preserved for future use.
                FacebookProfileListing.objects.create(
                    url=facebook_profile_url,
                    user=user_instance,
                    status="pending",
                    profile_id=seller_id,
                    total_listings=0
                )
                results.append("Facebook: profile listing record created")

        if user_instance.custom_domain_url:
            custom_domain_profile_url = user_instance.custom_domain_url
            adapter = resolve_for_url(custom_domain_profile_url)
            if adapter is None:
                logger.warning(
                    f"Could not resolve adapter for custom domain URL {custom_domain_profile_url}"
                )
                results.append("Custom domain: invalid URL")
            elif CustomDomainProfileListing.objects.filter(
                url=custom_domain_profile_url, user=user_instance, profile_id=adapter.HOST
            ).exists():
                logger.info("Custom domain URL has already been processed for this user.")
                results.append("Custom domain: already processed")
            else:
                success, message = get_custom_domain_listings(custom_domain_profile_url, user_instance)
                if success:
                    logger.info("Successfully retrieved and scheduled custom domain listings.")
                else:
                    logger.error(f"Custom domain listings fetch failed: {message}")
                results.append(f"Custom domain: {message}")

        if not results:
            logger.warning("No dealership URL (Gumtree, Facebook or DNA Car Sales) found for the approved user.")
            return "No dealership URL found for this approved user."

        return " | ".join(results)

    except Exception as e:
        logger.exception("An unexpected error occurred while processing profile listings.")
        return f"An error occurred while processing: {str(e)}"
    
# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def generate_and_send_monthly_invoices(self):
#     logger.info("Invoice generation task started.")
#     cutoff_date = timezone.now().replace(day=1)
#     today_date = timezone.now().strftime("%d/%m/%Y")

#     approved_users = User.objects.filter(is_approved=True).all()
#     logger.info(f"Found {approved_users.count()} approved users with subscription date <= {cutoff_date}.")
#     try:
#         for current_user in approved_users:
#             logger.info(f"Processing user: {current_user.email} (ID: {current_user.id})")
#             already_invoice_send=Invoice.objects.filter(user=current_user,created_at__gte=cutoff_date).first()
#             if already_invoice_send:
#                 logger.info(f"Invoice already sent for the user {current_user.email}")
#                 continue
#             facebook_listing_dict = {}
#             total_due = 0
#             username = current_user.contact_person_name
#             invoice_rows = []

#             # Listings and Relistings
#             facebook_listings = VehicleListing.objects.filter(
#                 user=current_user, status__in=["completed","sold"],
#                 listed_on__gte=cutoff_date
#             )
#             relist_facebook_listing = RelistingFacebooklisting.objects.filter(
#                 user=current_user,
#                 relisting_date__gte=cutoff_date
#             )
#             logger.info(f"User {current_user.email} - New listings: {facebook_listings.count()}, Relistings: {relist_facebook_listing.count()}")

#             # Process listings
#             for listing in facebook_listings:
#                 listing_id = listing.id
#                 facebook_listing_dict[listing_id] = {
#                     "list_id": listing.list_id,
#                     "year": listing.year,
#                     "make": listing.make,
#                     "model": listing.model,
#                     "rate": listing.rate,
#                     "user": listing.user,
#                     "listing_date": [listing.created_at],
#                     "Relisting_time": 1
#                 }

#             for relisting in relist_facebook_listing:
#                 listing = relisting.listing
#                 listing_id = listing.id

#                 if listing_id in facebook_listing_dict:
#                     facebook_listing_dict[listing_id]["Relisting_time"] += 1
#                     facebook_listing_dict[listing_id]["listing_date"].append(relisting.relisting_date)
#                 else:
#                     facebook_listing_dict[listing_id] = {
#                         "list_id": listing.list_id,
#                         "year": listing.year,
#                         "make": listing.make,
#                         "model": listing.model,
#                         "rate": listing.rate,
#                         "user": listing.user,
#                         "listing_date": [relisting.relisting_date],
#                         "Relisting_time": 1
#                     }

#             # Generate invoice content
#             for data in facebook_listing_dict.values():
#                 car_id = data["list_id"]
#                 car_name = f"{data['year']} {data['make']} {data['model']}"
#                 times_relisted = data["Relisting_time"]
#                 relist_dates = ", ".join([d.strftime("%d/%m/%Y %I:%M %p") for d in data["listing_date"]])
#                 total = data["rate"] * times_relisted
#                 total_due += total

#                 invoice_rows.append({
#                     "car_id": car_id,
#                     "car_name": car_name,
#                     "relist_count": times_relisted,
#                     "relist_dates": relist_dates,
#                     "total": f"${total}"
#                 })

#             # Generate invoice ID
#             invoice_id = str(uuid.uuid4()).split("-")[0].upper()

#             # Save to Invoice model
#             Invoice.objects.create(
#                 invoice_id=invoice_id,
#                 user=current_user,
#                 details=str(invoice_rows),
#                 total_amount=total_due
#             )
#             logger.info(f"Invoice {invoice_id} saved for user {current_user.email} - Total Due: ${total_due}")

#             # Create Excel file
#             wb = Workbook()
#             ws = wb.active
#             ws.append(["Car ID", "Car Name", "Number of Times Relisted", "Relist Dates & Times", "Total"])
#             for row in invoice_rows:
#                 ws.append([row["car_id"], row["car_name"], row["relist_count"], row["relist_dates"], row["total"]])
#             ws.append(["Total", "", sum(row["relist_count"] for row in invoice_rows), "", f"${total_due}"])

#             from io import BytesIO
#             file_stream = BytesIO()
#             wb.save(file_stream)
#             file_stream.seek(0)
#             logger.info(" - Excel invoice file created.")

#             # Create HTML invoice (use a template if desired)
#             html_invoice = render_to_string("listings/invoice_template.html", {
#                 "invoice_id": invoice_id,
#                 "invoice_date": today_date,
#                 "user_name": username,
#                 "total_due": f"${total_due}",
#                 "invoice_rows": invoice_rows,
#             })
#             logger.info(" - HTML invoice rendered.")

#             # Send email
#             email = EmailMessage(
#                 subject=f"Invoice #{invoice_id}",
#                 body=html_invoice,
#                 from_email=EMAIL_HOST_USER,
#                 to=[current_user.email]
#             )
#             email.content_subtype = "html"
#             email.attach(f"Invoice_{invoice_id}.xlsx", file_stream.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
#             email.send()
#             logger.info(f"Invoice #{invoice_id} sent to {current_user.email}")
#             time.sleep(random.randint(settings.SIMPLE_DELAY_START_TIME, settings.SIMPLE_DELAY_END_TIME))
#     except Exception as e:
#         logger.exception(f"Error processing invoice for user {current_user.email}: {str(e)}")
#     logger.info("Monthly invoice generation task completed.")




# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def check_images_upload_status(self):
#     """Check images upload status"""
#     logger.info("Checking images upload status against listings")
#     vehicle_listings = list(VehicleListing.objects.filter(status="completed", is_relist=False, has_images=False))
#     relistings = list(RelistingFacebooklisting.objects.filter(
#         listing__status="completed", listing__is_relist=True,
#         last_relisting_status=False,
#         status="completed", listing__has_images=False
#     ))
#     if vehicle_listings or relistings:
#         combined_listings = vehicle_listings + relistings
#         while combined_listings:
#             current_listing = combined_listings.pop(0)
#             time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#             logger.info(f"Checking images upload status for the {'vehicle listing' if isinstance(current_listing, VehicleListing) else 'relisting'} {current_listing.id}")
#             if isinstance(current_listing, VehicleListing):
#                 logger.info(f"item.price: {current_listing.price}")
#                 logger.info(f"item.listed_on: {timezone.localtime(current_listing.listed_on)}")
#                 listing_date = timezone.localtime(current_listing.listed_on)
#                 price = current_listing.price
#                 listing=current_listing
#                 relisting = None
#                 user= current_listing.user
#                 search_query = f"{current_listing.year} {current_listing.make} {current_listing.model}"
#             else:
#                 logger.info(f"item.listing.price: {current_listing.listing.price}")
#                 logger.info(f"item.relisting_date: {timezone.localtime(current_listing.relisting_date)}")
#                 listing_date = timezone.localtime(current_listing.relisting_date)
#                 price = current_listing.listing.price
#                 listing=current_listing.listing
#                 relisting = current_listing
#                 user = current_listing.user
#                 search_query = f"{current_listing.listing.year} {current_listing.listing.make} {current_listing.listing.model}"
#
#             # ⏱️ Cooldown logic
#             if not should_check_images_upload_status_time(user):
#                 logger.info(f"10-minute cooldown for user {user.email}")
#                 combined_listings.append(current_listing)  # Requeue to check later
#                 continue
#             logger.info(f"Checking images upload status for the {'vehicle listing' if isinstance(current_listing, VehicleListing) else 'relisting'} {current_listing.id}")
#             credentials = FacebookUserCredentials.objects.filter(user=user).first()
#             if not credentials or not credentials.session_cookie or not credentials.status or credentials.session_cookie == {}:
#                 if credentials:
#                     credentials.status = False
#                     credentials.save()
#                     send_status_reminder_email(credentials)
#                 logger.warning(f"No valid Facebook credentials for user {user.email}")
#                 continue
#             logger.info(f"Credentials found for user {user.email}")
#             logger.info(f"Searching and deleting the {'vehicle listing' if isinstance(current_listing, VehicleListing) else 'relisting'} {search_query}")
#             time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#
#             # Perform search and delete operation
#             response = verify_facebook_listing_images_upload(search_query, price, listing_date, credentials.session_cookie)
#             user.last_images_check_status_time = timezone.now()
#             user.save()
#             if response[0] == 1:  #Image upload successful
#                 logger.info(f"{'Vehicle listing' if isinstance(current_listing, VehicleListing) else 'Relisting'} has images uploaded")
#                 listing.has_images = True
#                 listing.save()
#             elif response[0] == 4: #Failed to check images upload status
#                 logger.info("failed to check images upload status. need to retry...")
#                 logger.info(f"Error: {response[1]}")
#                 if listing.retry_count < MAX_RETRIES_ATTEMPTS:
#                     listing.retry_count += 1
#                     listing.save()    
#                 else:
#                     #send email to user
#                     logger.info(f"Max retries reached for user {user.email} and listing title {search_query}")
#                     logger.info(f"Error: {response[1]}")
#                     logger.info("send email to user")
#                     send_missing_listing_notification(listing.list_id, listing.year, listing.make, listing.model, listing.listed_on, listing.price, user.email)
#                 # save logs into db    ---------------------------------------------------------------------------
#                 #-----------------------------------------------------------------------------------
#                 #-----------------------------------------------------------------------------------
#                 continue
#             elif response[0] == 5: #facebook login failed
#                 logger.info(f"Facebook login failed for user {user.email}. please check your credentials")
#                 logger.info(f"Error: {response[1]}")
#                 handle_retry_or_disable_credentials(credentials, user)
#                 continue
#             elif response[0] == 6:
#                 logger.info(f"No matching listing found for the user {user.email} and listing title {search_query}")
#                 logger.info(f"response[1]: {response[1]}")
#                 logger.info(f"number of retries: {listing.retry_count}")
#                 listing.delete()
#             elif response[0] == 0: #No matching listing found
#                 logger.info(f"listing found for the {'vehicle listing' if isinstance(current_listing, VehicleListing) else 'relisting'} {search_query} has no images uploaded, Successfully deleted and marked as failed")
#                 logger.info(f"info: {response[1]}")
#                 if relisting:
#                     relisting.status = "failed"
#                     relisting.last_relisting_status = False
#                     relisting.save()
#                 else:
#                     current_listing.status = "failed"
#                     current_listing.is_relist = False
#                     current_listing.retry_count = 0
#                     current_listing.has_images = False
#                     current_listing.save()
#                 continue
#             else: #Image upload failed
#                 logger.info(f"{'Vehicle listing' if isinstance(current_listing, VehicleListing) else 'Relisting'} has no images uploaded")
#                 logger.info(f"info: {response[1]}")
#                 continue
#     else:
#         logger.info("No vehicle listings or relistings found for checking images upload status")
#
#
# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def reset_listing_count_for_users_task(self):
#     """Reset listing count for users - Optimized version"""
#     logger.info("Resetting listing count for users")
#
#     # Get all approved users and reset their daily_listing_count in bulk
#     users = User.objects.filter(is_approved=True).all()
#     user_count = users.count()
#
#     if user_count == 0:
#         logger.info("No approved users found to reset listing count")
#         return
#     # Update all users in a single database query
#     updated_count = users.update(daily_listing_count=0)
#
#     logger.info(f"Listing count reset for {updated_count} approved users")
#     logger.info("Listing count reset task completed")
#
# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def send_daily_activity_report(self):
#     """Send daily listing activity report to admin email"""
#     logger.info("Generating daily activity report")
    
#     today = timezone.now().date()
#     yesterday = today - timedelta(days=1)
    
#     try:
#         # Get approved users
#         approved_users = User.objects.filter(is_approved=True)
        
#         # Generate per-user statistics
#         user_stats = []
#         for user in approved_users:
#             # Get Facebook credentials status
#             try:
#                 fb_credential = FacebookUserCredentials.objects.filter(user=user).first()
#                 if fb_credential:
#                     credential_status = 'Active' if fb_credential.status else 'Inactive'
#                 else:
#                     credential_status = 'Not Found'
#             except:
#                 credential_status = 'Not Found'
            
#             # Total active listings (completed)
#             total_active_listings = VehicleListing.objects.filter(
#                 user=user, status='completed'
#             ).count()
            
#             # Pending listings
#             pending_listings = VehicleListing.objects.filter(
#                 user=user, status='pending'
#             ).count()
            
#             # Failed listings
#             failed_listings = VehicleListing.objects.filter(
#                 user=user, status='failed'
#             ).count()
            
#             # Yesterday listings
#             yesterday_listings = VehicleListing.objects.filter(
#                 user=user, status='completed', listed_on__date=yesterday
#             ).count()
            
#             # Yesterday relistings
#             yesterday_relistings = RelistingFacebooklisting.objects.filter(
#                 user=user, relisting_date__date=yesterday, status='completed'
#             ).count()
            
#             # Yesterday failed relistings
#             yesterday_failed_relistings = RelistingFacebooklisting.objects.filter(
#                 user=user, relisting_date__date=yesterday, status='failed'
#             ).count()
            
#             # Total failed relistings
#             total_failed_relistings = RelistingFacebooklisting.objects.filter(
#                 user=user, status='failed'
#             ).count()
            
#             # Total relistings (successful)
#             total_relistings = RelistingFacebooklisting.objects.filter(
#                 user=user, status='completed'
#             ).count()
            
#             # Total listing count
#             total_listing_count = VehicleListing.objects.filter(user=user).count()
            
#             user_stats.append({
#                 'email': user.email,
#                 'dealership_name': user.dealership_name or 'N/A',
#                 'contact_person_name': user.contact_person_name or 'N/A',
#                 'total_active_listings': total_active_listings,
#                 'pending_listings': pending_listings,
#                 'failed_listings': failed_listings,
#                 'yesterday_listings': yesterday_listings,
#                 'yesterday_relistings': yesterday_relistings,
#                 'yesterday_failed_relistings': yesterday_failed_relistings,
#                 'total_failed_relistings': total_failed_relistings,
#                 'total_relistings': total_relistings,
#                 'total_listing_count': total_listing_count,
#                 'credential_status': credential_status
#             })
        
#         # Prepare report data (no CSV, no detailed listings)
#         report_data = {
#             'report_date': yesterday.strftime('%Y-%m-%d'),
#             'generated_at': timezone.now().strftime('%Y-%m-%d %H:%M:%S'),
#             'approved_users_count': approved_users.count(),
#             'user_statistics': user_stats
#         }
        
#         # Render HTML email
#         html_content = render_to_string('listings/daily_report_template.html', report_data)
        
#         # Send email to admin (no CSV attachment)
#         email = EmailMessage(
#             subject=f"Daily Activity Report - {yesterday.strftime('%Y-%m-%d')}",
#             body=html_content,
#             from_email=EMAIL_HOST_USER,
#             to=[ADMIN_EMAIL]
#         )
#         email.content_subtype = 'html'
#         email.send()
        
#         logger.info(f"Daily report sent to {ADMIN_EMAIL}")
        
#     except Exception as e:
#         logger.error(f"Error sending daily report to {ADMIN_EMAIL}: {e}")
    
#     logger.info("Daily activity report task completed")


@shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
def cleanup_old_logs(self):
    """Remove log entries older than 30 days from log files, preserving newer entries"""
    logger.info("Starting log cleanup task")    
    log_directory = settings.LOG_DIR
    cutoff_date = timezone.now() - timedelta(days=7)
    processed_files = 0
    total_lines_removed = 0
    
    try:
        if not os.path.exists(log_directory):
            logger.warning(f"Log directory {log_directory} does not exist")
            return
        
        for filename in os.listdir(log_directory):
            file_path = os.path.join(log_directory, filename)
            
            if os.path.isfile(file_path) and filename.endswith('.log'):
                lines_removed = _clean_log_file(file_path, cutoff_date)
                if lines_removed > 0:
                    total_lines_removed += lines_removed
                    logger.info(f"Cleaned {lines_removed} old entries from {filename}")
                processed_files += 1
        
        logger.info(f"Log cleanup completed. Processed {processed_files} files, removed {total_lines_removed} old entries")
        
    except Exception as e:
        logger.error(f"Error during log cleanup: {e}")
        raise


# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def cleanup_high_retry_listings(self):
#     """Delete listings with retry_count >= 10"""
#     logger.info("Starting cleanup of high retry count listings")
#
#     try:
#         # Get listings with retry_count >= 10
#         high_retry_listings = VehicleListing.objects.filter(retry_count__gte=15)
#         deleted_count = high_retry_listings.count()
#
#         if deleted_count == 0:
#             logger.info("No listings found with retry_count >= 10")
#             return
#
#         # Log details before deletion
#         for listing in high_retry_listings:
#             logger.info(f"Deleting listing: {listing.year} {listing.make} {listing.model} "
#                        f"(ID: {listing.list_id}, User: {listing.user.email}, Retries: {listing.retry_count})")
#
#         # Delete all high retry listings
#         high_retry_listings.delete()
#
#         logger.info(f"Cleanup completed. Deleted {deleted_count} listings with retry_count >= 10")
#
#     except Exception as e:
#         logger.error(f"Error during high retry listings cleanup: {e}")
#         raise
#

# @shared_task(bind=True, base=CustomExceptionHandler, queue='relister_queue')
# def remove_duplicate_listings_task(self):
#     """
#     Optimized task to remove duplicate listings from Facebook Marketplace for approved users.
#     This task handles both duplicate detection and deletion in an optimized workflow.
#     """
#     logger.info("Starting optimized duplicate listings removal task")
#
#     # Initialize counters
#     processed_users = 0
#     total_deleted = 0
#     total_searched = 0
#     total_errors = 0
#
#     try:
#         # Get all approved users with valid credentials in a single query
#         users = User.objects.filter(
#             is_approved=True,
#             facebookusercredentials__isnull=False,
#             facebookusercredentials__status=True
#         ).distinct()
#
#         if not users.exists():
#             logger.info("No approved users with valid credentials found")
#             return
#
#         logger.info(f"Processing {users.count()} approved users with valid credentials")
#
#         for user in users:
#             try:
#                 logger.info(f"Processing user: {user.email} (ID: {user.id})")
#
#                 # Get credentials
#                 credential = FacebookUserCredentials.objects.filter(user=user).first()
#                 if not credential:
#                     logger.warning(f"No credentials found for user {user.email}")
#                     continue
#
#                 # Double-check credential validity
#                 if not credential.session_cookie or credential.session_cookie == {}:
#                     logger.warning(f"Invalid session cookie for user {user.email}")
#                     credential.status = False
#                     credential.save()
#                     send_status_reminder_email(credential)
#                     continue
#
#                 # Check rate limiting
#                 if user.last_delete_listing_time:
#                     time_since_last = timezone.now() - user.last_delete_listing_time
#                     if time_since_last < timedelta(minutes=5):
#                         logger.info(f"Rate limit active for user {user.email}, skipping")
#                         continue
#
#                 # Step 1: Get recently completed listings to check for duplicates
#                 today = timezone.now().date()
#                 yesterday = today - timedelta(days=1)
#
#                 recent_vehicle_listings = VehicleListing.objects.filter(
#                     user=user, 
#                     is_relist=False, 
#                     status='completed',
#                     listed_on__date__gte=yesterday
#                 )
#
#                 recent_relistings = RelistingFacebooklisting.objects.filter(
#                     user=user,
#                     status="completed", 
#                     listing__is_relist=True,
#                     last_relisting_status=False, 
#                     listing__status='completed',
#                     relisting_date__date__gte=yesterday
#                 )
#
#                 # Step 2: Get existing duplicate listings that need processing
#                 duplicate_vehicle_listings = VehicleListing.objects.filter(
#                     user=user, 
#                     is_relist=False, 
#                     status='duplicate'
#                 )
#
#                 duplicate_relistings = RelistingFacebooklisting.objects.filter(
#                     user=user,
#                     status="duplicate", 
#                     listing__is_relist=True,
#                     last_relisting_status=False, 
#                     listing__status='completed'
#                 )
#
#                 logger.info(f"User {user.email}: "
#                           f"Recent listings: {recent_vehicle_listings.count()}, "
#                           f"Recent relistings: {recent_relistings.count()}, "
#                           f"Duplicate listings: {duplicate_vehicle_listings.count()}, "
#                           f"Duplicate relistings: {duplicate_relistings.count()}")
#
#                 user_processed = False
#
#                 # Step 4: Process confirmed duplicate listings (deletion operation)
#                 if recent_vehicle_listings.exists() or recent_relistings.exists():
#                     try:
#                         logger.info(f"Deleting confirmed duplicates for user {user.email}")
#                         deleted_count, error_count = find_and_delete_duplicate_listing_sync(
#                             credential, recent_vehicle_listings, recent_relistings
#                         )
#                         total_deleted += deleted_count
#                         total_errors += error_count
#                         user_processed = True
#
#                     except Exception as e:
#                         logger.error(f"Error deleting duplicates for user {user.email}: {e}")
#                         total_errors += 1
#
#                 # Step 3: Process recent listings to find duplicates (search operation)
#                 if duplicate_vehicle_listings.exists() or duplicate_relistings.exists():
#                     try:
#                         logger.info(f"Searching for duplicates in recent listings for user {user.email}")
#                         search_facebook_listing_sync(credential, duplicate_vehicle_listings, duplicate_relistings)
#                         total_searched += duplicate_vehicle_listings.count() + duplicate_relistings.count()
#                         user_processed = True
#
#                         # Small delay between operations
#                         time.sleep(random.randint(2, 5))
#
#                     except Exception as e:
#                         logger.error(f"Error searching for duplicates for user {user.email}: {e}")
#                         total_errors += 1
#
#                 if user_processed:
#                     processed_users += 1
#                     # Update user's last processing time
#                     user.last_delete_listing_time = timezone.now()
#                     user.save()
#
#                     # Delay between users to avoid overwhelming Facebook
#                     time.sleep(random.randint(settings.DELAY_START_TIME_BEFORE_ACCESS_BROWSER, 
#                                            settings.DELAY_END_TIME_BEFORE_ACCESS_BROWSER))
#
#             except Exception as e:
#                 logger.error(f"Error processing user {user.email}: {e}")
#                 total_errors += 1
#                 continue
#
#         # Final statistics
#         logger.info(f"Duplicate removal task completed successfully!")
#         logger.info(f"Statistics: Users processed: {processed_users}, "
#                    f"Listings searched: {total_searched}, "
#                    f"Duplicates deleted: {total_deleted}, "
#                    f"Errors: {total_errors}")
#
#         return {
#             'users_processed': processed_users,
#             'listings_searched': total_searched,
#             'duplicates_deleted': total_deleted,
#             'errors': total_errors
#         }
#
#     except Exception as e:
#         logger.error(f"Critical error in duplicate removal task: {e}")
#         raise
#

@shared_task(base=CustomExceptionHandler, queue='scheduling_queue')
def check_trial_expiry_task():
    """
    Daily task that:
    1. Sends warning emails at 7 days and 4 days before trial_end_date.
       (The trial is 14 days, so a 14-day warning would land on sign-up day
       together with the welcome email — the first reminder is at 7 days.)
    2. On the expiry date: sets account_status = 'trial_expired' and sends expiry email.
    Runs once per day via Celery Beat.
    """
    from VehicleListing.utils import send_trial_expiry_notification

    logger.info("Starting daily trial expiry check")
    now = timezone.now()
    today = now.date()

    # --- 7-day warning ---
    target_7 = today + timedelta(days=7)
    users_7 = User.objects.filter(
        account_status='trial',
        trial_end_date__date=target_7,
    )
    for user in users_7:
        logger.info(f"Sending 7-day trial warning to {user.email}")
        send_trial_expiry_notification(user, days_remaining=7)

    # --- 4-day warning ---
    target_4 = today + timedelta(days=4)
    users_4 = User.objects.filter(
        account_status='trial',
        trial_end_date__date=target_4,
    )
    for user in users_4:
        logger.info(f"Sending 4-day trial warning to {user.email}")
        send_trial_expiry_notification(user, days_remaining=4)

    # --- Expiry: trial_end_date is today or in the past ---
    expired_users = User.objects.filter(
        account_status='trial',
        trial_end_date__date__lte=today,
    )
    for user in expired_users:
        logger.info(f"Trial expired for {user.email} — updating status and sending expiry email")
        user.account_status = 'trial_expired'
        user.trial_used = True  # Ensure trial cannot be reclaimed even for legacy accounts
        user.save(update_fields=['account_status', 'trial_used'])
        send_trial_expiry_notification(user, days_remaining=0)

    logger.info(
        f"Trial expiry check complete. "
        f"7d warnings: {users_7.count()}, "
        f"4d warnings: {users_4.count()}, "
        f"Expired: {expired_users.count()}"
    )


@shared_task(
    bind=True,
    base=CustomExceptionHandler,
    queue='image_ingest_queue',
    rate_limit=settings.VEHICLE_IMAGE_DOWNLOAD_RATE_LIMIT,
    autoretry_for=(RequestException, BotoCoreError, ClientError),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
)
def process_vehicle_listing_image_task(self, vehicle_listing_image_id):
    """
    Download one scraped photo, dedupe/convert/upload it via image_pipeline,
    and link the VehicleListingImage slot to the resulting HostedImage.
    Rate-limited and queued separately (image_ingest_queue) from the scraping
    /relisting queues so a burst of new listings can't hammer Gumtree/dealer
    sites with concurrent image downloads.
    """
    try:
        slot = VehicleListingImage.objects.select_related('hosted_image', 'listing').get(pk=vehicle_listing_image_id)
    except VehicleListingImage.DoesNotExist:
        return  # listing/slot was deleted (e.g. relisted again) before this ran

    if slot.status == VehicleListingImage.STATUS_READY and slot.hosted_image_id:
        return  # already processed — guards against duplicate task delivery

    slot.status = VehicleListingImage.STATUS_PROCESSING
    slot.save(update_fields=['status', 'updated_at'])

    try:
        image_bytes = download_image_bytes(slot.source_url, timeout=settings.VEHICLE_IMAGE_DOWNLOAD_TIMEOUT)
        content_hash = content_hash_for(image_bytes)
        # Every listing source (Gumtree included) now publishes to Facebook from
        # our own hosted copy — see _resolve_extension_images — so every photo
        # needs the FB-safe JPEG upload variant, not just custom-domain ones.
        hosted_image, uploaded = get_or_create_ready_hosted_image(
            content_hash, slot.source_url, image_bytes,
            build_upload_variant=True,
        )
    except (RequestException, BotoCoreError, ClientError) as exc:
        # Only mark FAILED on the last attempt — autoretry_for below will keep
        # retrying (with backoff) until then, and a later success should win.
        # Between retries the slot stays QUEUED (a retry IS scheduled), so the
        # lazy trigger (ensure_listing_image_ingest) sees it as in-flight and
        # doesn't enqueue a duplicate task on the next images-status poll.
        is_final_attempt = self.request.retries >= self.max_retries
        slot.retry_count = self.request.retries + 1
        slot.error_message = str(exc)[:2000]
        slot.status = VehicleListingImage.STATUS_FAILED if is_final_attempt else VehicleListingImage.STATUS_QUEUED
        slot.save(update_fields=['retry_count', 'error_message', 'status', 'updated_at'])
        raise
    except Exception as exc:
        # Not a transient network/S3 error (corrupt image, unsupported format,
        # HTML error page instead of an image, ...) — retrying won't help.
        slot.retry_count += 1
        slot.error_message = str(exc)[:2000]
        slot.status = VehicleListingImage.STATUS_FAILED
        slot.save(update_fields=['retry_count', 'error_message', 'status', 'updated_at'])
        image_logger.error(
            "Permanently failed to process image %s for listing %s: %s",
            slot.source_url, slot.listing_id, exc,
        )
        return

    slot.hosted_image = hosted_image
    slot.status = VehicleListingImage.STATUS_READY
    slot.error_message = None
    slot.save(update_fields=['hosted_image', 'status', 'error_message', 'updated_at'])
    image_logger.info(
        "%s image for listing %s (hash=%s)",
        "Uploaded new" if uploaded else "Deduped existing",
        slot.listing_id, content_hash,
    )


@shared_task(
    bind=True,
    base=CustomExceptionHandler,
    queue='image_ingest_queue',
    autoretry_for=(BotoCoreError, ClientError),
    retry_backoff=True,
    max_retries=3,
)
def gc_hosted_image_task(self, hosted_image_id):
    """
    Delete a HostedImage's S3 objects once nothing references it any more.
    Enqueued (via transaction.on_commit) by signals.py whenever a
    VehicleListingImage row is deleted — i.e. a listing was permanently
    removed, or a relist dropped a photo from the set. Re-checks referencing
    rows at run time (not just at enqueue time) so a listing recreated in the
    gap between enqueue and execution doesn't lose its images.
    """
    if VehicleListingImage.objects.filter(hosted_image_id=hosted_image_id).exists():
        return  # still referenced by at least one listing

    try:
        hosted_image = HostedImage.objects.get(pk=hosted_image_id)
    except HostedImage.DoesNotExist:
        return

    delete_variants_from_s3(hosted_image)
    hosted_image.delete()
    image_logger.info("Garbage-collected HostedImage %s (hash=%s)", hosted_image_id, hosted_image.content_hash)