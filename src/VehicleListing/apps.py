# VehicleListing/apps.py

from django.apps import AppConfig
from django.conf import settings
from django.db.models.signals import post_migrate
from django.dispatch import receiver

class VehiclelistingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'VehicleListing'


    def ready(self):
        from django_celery_beat.models import PeriodicTask, CrontabSchedule
        import logging

        from . import signals  # noqa: F401 — registers the HostedImage S3-cleanup receiver

        # weak=False: Django holds signal receivers by weak reference, and this
        # function is a local of ready() — once ready() returns nothing else
        # references it, so it was garbage-collected and post_migrate silently
        # created none of the Beat rows. dispatch_uid keeps it connected once
        # even if ready() runs twice (tests).
        @receiver(post_migrate, weak=False, dispatch_uid="team_alerts_beat_tasks")
        def setup_periodic_tasks(sender, **kwargs):
            # post_migrate fires once per app_config; only run our setup when
            # this app's migrations finish. Filtering by sender= in @receiver()
            # doesn't work here because Django sends the AppConfig **instance**
            # but the decorator captured the class — no match would ever fire.
            if getattr(sender, 'name', None) != 'VehicleListing':
                return
            try:
                # Define all required crontab times.
                #
                # TIMEZONE — these hours are NOT UTC, whatever the names below say.
                # get_or_create() never passes `timezone`, so each row takes
                # CrontabSchedule's default, which is CELERY_TIMEZONE. The rows
                # live in production with timezone=Australia/Perth (UTC+8), so
                # "hour='3,8'" fires at 19:00 and 00:00 UTC, not 03:00 and 08:00.
                # src/.env now says CELERY_TIMEZONE=UTC, but get_or_create matches
                # on minute/hour only, so the existing Perth rows are reused and
                # keep their stored timezone — a fresh database would create them
                # as UTC and every task would run 8 hours earlier. Reconcile this
                # deliberately (and tell the client), not by editing a comment.
                # The key names are left as-is so the diff stays reviewable.
                crontab_map = {
                    "twice_daily_3am_8am_utc": CrontabSchedule.objects.get_or_create(minute='0', hour='3,8')[0],
                    # Gumtree check hours from GUMTREE_CHECK_HOURS_UTC (default "3,8,13" — 3 am, 8 am and 1 pm Perth).
                    # (day_of_week etc. are spelled out so the lookup cannot also match a
                    # same-hour row with a different day, e.g. the Monday weekly test.)
                    "gumtree_check_hours": CrontabSchedule.objects.get_or_create(
                        minute='0',
                        hour=','.join(sorted({str(int(h)) for h in str(getattr(settings, 'GUMTREE_CHECK_HOURS_UTC', '3,8')).split(',')
                                              if h.strip().isdigit() and 0 <= int(h) <= 23}, key=int)) or '3,8',
                        day_of_week='*', day_of_month='*', month_of_year='*',
                    )[0],
                    # Daily Gumtree ⇄ database missing-ads check; hour from GUMTREE_MISSING_CHECK_HOUR_UTC.
                    "gumtree_missing_daily": CrontabSchedule.objects.get_or_create(
                        minute='0', hour=str(max(0, min(23, int(getattr(settings, 'GUMTREE_MISSING_CHECK_HOUR_UTC', 9))))),
                        day_of_week='*', day_of_month='*', month_of_year='*',
                    )[0],
                    "monthly_4am": CrontabSchedule.objects.get_or_create(minute='0', hour='4', day_of_month='last')[0],
                    "daily_2am": CrontabSchedule.objects.get_or_create(minute='0', hour='2')[0],
                    "daily_1am": CrontabSchedule.objects.get_or_create(minute='0', hour='1')[0],
                    "daily_5am": CrontabSchedule.objects.get_or_create(minute='0', hour='5')[0],
                    "daily_midnight_5": CrontabSchedule.objects.get_or_create(minute='5', hour='0')[0],
                    "daily_midnight_10": CrontabSchedule.objects.get_or_create(minute='10', hour='0')[0],
                    "daily_6am": CrontabSchedule.objects.get_or_create(minute='0', hour='6')[0],
                    # Daily Gumtree ⇄ Facebook ad-by-ad comparison; hour from LISTING_COMPARE_HOUR_UTC.
                    "listing_compare_daily": CrontabSchedule.objects.get_or_create(
                        minute='0', hour=str(max(0, min(23, int(getattr(settings, 'LISTING_COMPARE_HOUR_UTC', 21))))))[0],
                    # Daily stale-dealer check (Gumtree fetch / extension report > 24 h on a working day).
                    "stale_dealer_daily": CrontabSchedule.objects.get_or_create(
                        minute='0', hour=str(max(0, min(23, int(getattr(settings, 'STALE_DEALER_CHECK_HOUR_UTC', 22))))))[0],
                    # Interval comes from HEALTHCHECK_INTERVAL_MINUTES in .env (default 5).
                    "healthcheck_interval": CrontabSchedule.objects.get_or_create(
                        minute=f"*/{max(1, min(59, int(getattr(settings, 'HEALTHCHECK_INTERVAL_MINUTES', 5))))}",
                        hour='*',
                    )[0],
                    # Interval comes from HOST_MONITOR_INTERVAL_MINUTES in .env (default 5).
                    "host_monitor_interval": CrontabSchedule.objects.get_or_create(
                        minute=f"*/{max(1, min(59, int(getattr(settings, 'HOST_MONITOR_INTERVAL_MINUTES', 5))))}",
                        hour='*',
                    )[0],
                    # Interval from SCHEDULE_MONITOR_INTERVAL_MINUTES in .env (default 60):
                    # under an hour → every N minutes; otherwise → every N/60 hours on the hour.
                    "schedule_monitor_interval": (lambda m: CrontabSchedule.objects.get_or_create(
                        minute=f"*/{m}" if m < 60 else '0',
                        hour='*' if m < 60 else f"*/{max(1, min(23, m // 60))}",
                    )[0])(max(1, int(getattr(settings, 'SCHEDULE_MONITOR_INTERVAL_MINUTES', 60)))),
                    # Beat fires at the ELEVATED cadence (every N hours); the task itself
                    # only calls ZenRows daily until usage passes the elevated threshold.
                    "zenrows_monitor_interval": CrontabSchedule.objects.get_or_create(
                        minute='15',
                        hour=f"*/{max(1, min(23, int(getattr(settings, 'ZENROWS_MONITOR_ELEVATED_INTERVAL_HOURS', 3))))}",
                    )[0],
                    # Interval from FAILURE_SPIKE_CHECK_MINUTES in .env (default 15).
                    "failure_spike_interval": CrontabSchedule.objects.get_or_create(
                        minute=f"*/{max(1, min(59, int(getattr(settings, 'FAILURE_SPIKE_CHECK_MINUTES', 15))))}",
                        hour='*',
                    )[0],
                    # Interval from RDS_MONITOR_INTERVAL_MINUTES in .env (default 30).
                    "rds_monitor_interval": CrontabSchedule.objects.get_or_create(
                        minute=f"*/{max(1, min(59, int(getattr(settings, 'RDS_MONITOR_INTERVAL_MINUTES', 30))))}",
                        hour='*',
                    )[0],
                    # Weekly alert-system test email: ALERT_WEEKLY_TEST_DAY / _HOUR from .env.
                    "weekly_alert_test": CrontabSchedule.objects.get_or_create(
                        minute='0',
                        hour=str(max(0, min(23, int(getattr(settings, 'ALERT_WEEKLY_TEST_HOUR', 9))))),
                        day_of_week=str(getattr(settings, 'ALERT_WEEKLY_TEST_DAY', 'mon')),
                    )[0],
                    # Monthly report: 1st of the month, MONTHLY_REPORT_HOUR from .env.
                    # Covers the PREVIOUS calendar month, so it must not run before
                    # that month has ended — day_of_month='1' guarantees that.
                    "monthly_report_1st": CrontabSchedule.objects.get_or_create(
                        minute='0',
                        hour=str(max(0, min(23, int(getattr(settings, 'MONTHLY_REPORT_HOUR', 7))))),
                        day_of_month='1',
                    )[0],
                }

                tasks = [
                    # {
                    #     "name": "Send_Daily_Activity_Report",
                    #     "task": "VehicleListing.tasks.send_daily_activity_report",
                    #     "crontab": crontab_map["daily_2am"],
                    # },
                    {
                        "name": "Clean_30_days_Old_logs",
                        "task": "VehicleListing.tasks.cleanup_old_logs",
                        "crontab": crontab_map["daily_1am"],
                    },
                    {
                        "name": "Check_Gumtree_Profile_Re-Listings",
                        "task": "VehicleListing.tasks.check_gumtree_profile_relisting_task",
                        "crontab": crontab_map["gumtree_check_hours"],
                    },
                    {
                        "name": "Check_Custom_Domain_Profile_Re-Listings",
                        "task": "VehicleListing.tasks.check_custom_domain_profile_relisting_task",
                        "crontab": crontab_map["twice_daily_3am_8am_utc"],
                    },
                    # {
                    #     "name": "Send_invoices_to_user",
                    #     "task": "VehicleListing.tasks.generate_and_send_monthly_invoices",
                    #     "crontab": crontab_map["monthly_4am"],
                    # },
                    {
                        "name": "Check_Trial_Expiry",
                        "task": "VehicleListing.tasks.check_trial_expiry_task",
                        # Runs every day at 00:05 UTC (just after midnight)
                        "crontab": crontab_map["daily_midnight_5"],
                    },
                    {
                        "name": "Mark_Overdue_Invoices",
                        "task": "payments.tasks.mark_overdue_invoices",
                        # Runs every day at 02:00 UTC
                        "crontab": crontab_map["daily_2am"],
                    },
                    {
                        "name": "Check_Subscription_Renewal_Warnings",
                        "task": "payments.tasks.check_subscription_renewal_task",
                        # Runs every day at 00:10 UTC (just after trial check at 00:05)
                        "crontab": crontab_map["daily_midnight_10"],
                    },
                    {
                        "name": "Report_Listing_Overage_Usage",
                        "task": "payments.tasks.report_active_overage_usage",
                        # Daily at 06:00 UTC — reports each dealer's active-over-quota
                        # overage to Stripe (action='set'). Dry-run until OVERAGE_BILLING_DRYRUN=False.
                        "crontab": crontab_map["daily_6am"],
                    },
                    {
                        "name": "Infrastructure_Health_Check",
                        "task": "team_alerts.tasks.infrastructure_health_check",
                        # DB + Redis every HEALTHCHECK_INTERVAL_MINUTES; alerts ADMIN_AND_TEAM
                        # after HEALTHCHECK_FAILURES_BEFORE_ALERT consecutive failures (all from .env).
                        "crontab": crontab_map["healthcheck_interval"],
                    },
                    {
                        "name": "Host_Resource_Monitor",
                        "task": "team_alerts.host_monitor.host_resource_monitor",
                        # Server disk (80% warn / 90% critical) + memory (<300 MB for 10 min);
                        # thresholds, interval and recipient all from .env.
                        "crontab": crontab_map["host_monitor_interval"],
                    },
                    {
                        "name": "Scheduled_Task_Monitor",
                        "task": "team_alerts.schedule_monitor.scheduled_task_monitor",
                        # Checks the Beat tasks above ran on schedule (+ grace); alerts ADMIN_AND_TEAM.
                        "crontab": crontab_map["schedule_monitor_interval"],
                    },
                    {
                        "name": "ZenRows_Usage_Monitor",
                        "task": "team_alerts.zenrows_monitor.zenrows_usage_monitor",
                        # Daily usage check (every 3 h once ≥80%); alerts ADMIN_AND_TEAM at 80%/95%
                        # and when credits are projected to run out before renewal.
                        "crontab": crontab_map["zenrows_monitor_interval"],
                    },
                    {
                        "name": "Failure_Spike_Monitor",
                        "task": "team_alerts.failure_monitor.failure_spike_monitor",
                        # Sudden rise in publish / delete / form-fill failures vs the 7-day norm → Kaz only.
                        "crontab": crontab_map["failure_spike_interval"],
                    },
                    {
                        "name": "RDS_Backup_Monitor",
                        "task": "team_alerts.rds_monitor.rds_backup_monitor",
                        # Sydney DB + Melbourne copy: latest restorable time > 1 h behind → ADMIN_AND_TEAM.
                        "crontab": crontab_map["rds_monitor_interval"],
                    },
                    {
                        "name": "Daily_Listing_Comparison",
                        "task": "team_alerts.listing_comparison_monitor.listing_comparison_monitor",
                        # Per dealer: cars missing on Facebook / unmatched on Facebook / photo-count
                        # mismatches (Gumtree vs what the extension uploaded) → one Kaz email per dealer.
                        "crontab": crontab_map["listing_compare_daily"],
                    },
                    {
                        "name": "Daily_Gumtree_Missing_Ads_Check",
                        "task": "team_alerts.gumtree_missing_ads_monitor.gumtree_missing_ads_monitor",
                        # Gumtree ads with no database row → automatic re-sync; still missing a day later → Kaz.
                        "crontab": crontab_map["gumtree_missing_daily"],
                    },
                    {
                        "name": "Daily_Stale_Dealer_Check",
                        "task": "team_alerts.stale_dealer_monitor.stale_dealer_monitor",
                        # Working days only: Gumtree ads not fetched / extension not reporting for 24 h → Kaz,
                        # with reminder + resolved through the central sender.
                        "crontab": crontab_map["stale_dealer_daily"],
                    },
                    {
                        "name": "Weekly_Alert_Test_Email",
                        "task": "team_alerts.alerting.weekly_alert_test_email",
                        # "[TEST]" email to ADMIN_ONLY and ADMIN_AND_TEAM once a week to prove alerts deliver.
                        "crontab": crontab_map["weekly_alert_test"],
                    },
                    {
                        "name": "monthly_report_of_relister",
                        "task": "team_alerts.monthly_report.monthly_report_of_relister",
                        # 1st of each month: one ADMIN_ONLY email covering the PREVIOUS
                        # calendar month — listings, deliveries, Gumtree/Facebook stats,
                        # failed checks and reliability, per dealer plus a total.
                        "crontab": crontab_map["monthly_report_1st"],
                    },
                ]

                # Remove obsolete beat rows from the previous DNA-named scheduling.
                obsolete_task_names = ["Check_DNACarSales_Profile_Re-Listings"]
                deleted, _ = PeriodicTask.objects.filter(name__in=obsolete_task_names).delete()
                if deleted:
                    logging.info(f"Deleted obsolete periodic tasks: {obsolete_task_names}")

                for t in tasks:
                    task_obj, created = PeriodicTask.objects.update_or_create(
                        name=t["name"],
                        defaults={
                            "task": t["task"],
                            "crontab": t["crontab"],
                            "interval": None,
                            "enabled": True,
                        }
                    )
                    action = "Created" if created else "Updated"
                    logging.info(f"{action} task: {t['name']}")

            except Exception as e:
                logging.warning(f"Periodic task setup skipped: {e}")


    # def ready(self):
    #     from django_celery_beat.models import PeriodicTask, IntervalSchedule, CrontabSchedule
    #     import logging

    #     @receiver(post_migrate)
    #     def setup_periodic_tasks(sender, **kwargs):
    #         try:
    #             # Define shared intervals and crontabs only once
    #             interval_map = {
    #                 "hourly": IntervalSchedule.objects.get_or_create(every=1, period=IntervalSchedule.HOURS)[0],
    #                 "daily": IntervalSchedule.objects.get_or_create(every=1, period=IntervalSchedule.DAYS)[0],
    #                 "twelve_hour": IntervalSchedule.objects.get_or_create(every=12, period=IntervalSchedule.HOURS)[0],
    #             }

    #             crontab_map = {
    #                 "evening": CrontabSchedule.objects.get_or_create(minute='0', hour='16-20')[0],
    #                 "last_day": CrontabSchedule.objects.get_or_create(minute='0', hour='0', day_of_month='last')[0],
    #                 "fixed_time": CrontabSchedule.objects.get_or_create(minute='0', hour='16')[0],
    #             }

    #             tasks = [
    #                 {
    #                     "name": "Create_Pending_Facebook_Listings",
    #                     "task": "VehicleListing.tasks.create_pending_facebook_marketplace_listing_task",
    #                     "interval": interval_map["hourly"],
    #                     "crontab": None,
    #                 },
    #                 {
    #                     "name": "Relist_7_Days_Facebook_Listings",
    #                     "task": "VehicleListing.tasks.relist_facebook_marketplace_listing_task",
    #                     "interval": interval_map["daily"],
    #                     "crontab": None,
    #                 },
    #                 {
    #                     "name": "Create_Failed_Facebook_Listings",
    #                     "task": "VehicleListing.tasks.create_failed_facebook_marketplace_listing_task",
    #                     "interval": interval_map["twelve_hour"],
    #                     "crontab": None,
    #                 },
    #                 {
    #                     "name": "Check_Facebook_Profile_Re-Listings",
    #                     "task": "VehicleListing.tasks.check_facebook_profile_relisting_task",
    #                     "interval": None,
    #                     "crontab": crontab_map["evening"],
    #                 },
    #                 {
    #                     "name": "Check_Gumtree_Profile_Re-Listings",
    #                     "task": "VehicleListing.tasks.check_gumtree_profile_relisting_task",
    #                     "interval": None,
    #                     "crontab": crontab_map["evening"],
    #                 },
    #                 {
    #                     "name": "Send_invoices_to_user",
    #                     "task": "VehicleListing.tasks.generate_and_send_monthly_invoices",
    #                     "interval": None,
    #                     "crontab": crontab_map["last_day"],
    #                 },
    #                 {
    #                     "name": "Check_Images_Upload_Status",
    #                     "task": "VehicleListing.tasks.check_images_upload_status",
    #                     "interval": interval_map["daily"],
    #                     "crontab": None,
    #                 },
    #                 {
    #                     "name": "Reset_Listing_Count_for_Users",
    #                     "task": "VehicleListing.tasks.reset_listing_count_for_users_task",
    #                     "interval": interval_map["daily"],
    #                     "crontab": None,
    #                 },
    #                 {
    #                     "name": "Send_Daily_Activity_Report",
    #                     "task": "VehicleListing.tasks.send_daily_activity_report",
    #                     "interval": None,
    #                     "crontab": crontab_map["fixed_time"],
    #                 },
    #             ]

    #             for t in tasks:
    #                 task_obj, created = PeriodicTask.objects.update_or_create(
    #                     name=t["name"],
    #                     defaults={
    #                         "task": t["task"],
    #                         "interval": t["interval"],
    #                         "crontab": t["crontab"],
    #                         "enabled": True,
    #                     }
    #                 )
    #                 action = "Created" if created else "Updated"
    #                 logging.info(f"{action} task: {t['name']}")

    #         except Exception as e:
    #             logging.warning(f"Periodic task setup skipped: {e}")