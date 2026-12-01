# AutoRelister alert guide

All monitoring emails come from one sender (`team_alerts/alerting.py`). Each
issue produces **one email when it starts**, a **`[STILL FAILING]` reminder
only if it is still broken after 24 hours** (`ALERT_REMIND_HOURS`), and one
**`[RESOLVED]` email when it is fixed**. A `[TEST]` email goes to both lists
every Monday 09:00 UTC; if it stops arriving, the alert system itself is broken.

Recipient lists are set in `.env`: `KAZ_ONLY` and `KAZ_AND_TEAM`
(comma-separated). `support@autorelister.com.au` is never used.

**Who acts:** *Kaz → dealer* means Kaz messages the dealer; no technical work.
*Tech team* means a developer or server action is needed.

## KAZ_ONLY — dealer and Facebook issues

| Email subject starts with | What it means | Who acts |
|---|---|---|
| `[ALERT] Facebook account restricted — <dealer>` | Facebook shows none of the dealer's published cars; the account is locked or restricted. Publishing is paused. | Kaz → dealer: check the Facebook account, resolve the restriction. |
| `[ALERT] Facebook security checkpoint — <dealer>` | Facebook sent the dealer to a security check / verification page. Nothing can be published until it is completed. | Kaz → dealer: complete the Facebook checkpoint, then click Check Again. |
| `[ALERT] Logged out of Facebook — <dealer>` | The dealer's browser has no Facebook login. | Kaz → dealer: log in to Facebook in Chrome. |
| `[ALERT] Gumtree check failing — <dealer>` | That dealer's Gumtree fetch failed on the scheduled run and on every automatic retry (~15 min and ~1 h later; one extra check follows ~2 h after that). The body quotes the exact rejection. One email per dealer until a fetch succeeds. | Kaz: if it says 402, top up ZenRows. Otherwise tech team (Gumtree blocking, profile URL changed). |
| `[ALERT] Gumtree ads missing from the database — <dealer>` | The daily Gumtree ⇄ database check found ads Gumtree returns that still have no record in AutoRelister a day after an automatic re-sync, so they are not being published. | Tech team: check the ad detail scrape for the listed ids. |
| `[ALERT] Gumtree listings dropped — <dealer>` | The 03:00/08:00 Gumtree check returned 0 listings, or under 50% of the previous run, for that dealer. A failed fetch is **not** counted as 0. | Kaz → dealer first (did they remove ads, change profile URL?). If the dealer changed nothing, tech team (Gumtree blocking). |
| `[ALERT] Gumtree ads not refreshed — <dealer>` | No successful Gumtree fetch for that dealer in 24 hours (checked on working days). Price/photo changes and removed ads are not being picked up. | Tech team: check the Gumtree Beat task and the dealer's profile URL. If the body says attempts are failing, see "Gumtree check failing". |
| `[ALERT] Extension not reporting — <dealer>` | The dealer's extension has not contacted the backend for 24 hours on a working day (Monday looks back over the weekend). Nothing is being published or relisted for them. | Kaz → dealer: is Chrome open with the extension on, and are they logged in? |
| `[ALERT] Listing mismatches — <dealer>: N issue(s)` | Daily ad-by-ad comparison of the dealer's Gumtree ads against their live Facebook listings. Each car is named with its issue: not on Facebook (and why, if the extension said), on Facebook but matched to no Gumtree ad, fewer photos on Facebook than expected (Facebook gets at most 18, so 25 vs 18 is fine, 25 vs 12 is not), or more photos than the Gumtree ad has. Sent once a day while issues exist; no email means everything matched. | Kaz → dealer for photo/missing-ad questions; tech team if many cars or many dealers at once. |
| `[ALERT] Spike in publish / delete / Facebook form-fill failures` | Failures in the last hour are far above the 7-day normal. Several dealers = Facebook changed something; one dealer = that account. | Tech team if several dealers; Kaz → dealer if one. |
| `[Action Required] Client has duplicate FB listings` | The extension found duplicate Marketplace listings for a dealer. | Kaz → dealer. |
| `[Action Required] Client FB account needs verification` | Legacy — no longer sent by current extension builds; the same event now arrives as `[ALERT] Facebook security checkpoint — <dealer>` above (one email, with a `[RESOLVED]`). | Kaz → dealer. |
| `[Action Required] Client has listings older than 7 days` | Listings were not relisted on schedule. | Kaz → dealer (is the extension open?); tech team if it persists. |

## KAZ_AND_TEAM — platform and server issues

| Email subject starts with | What it means | Who acts |
|---|---|---|
| `[ALERT] Relister website is DOWN` / `Relister api is DOWN` | The public site or API failed 2 consecutive checks from outside the server. | Tech team, immediately. |
| `[ALERT] Relister database is DOWN` | The backend cannot reach PostgreSQL (2 consecutive checks). Publishing, syncs and logins fail. | Tech team, immediately. |
| `[ALERT] Relister redis is DOWN` | Redis failed 2 consecutive checks made from outside the server (Celery cannot run without it, so this one is sent by the external uptime cron through Amazon SES). Scheduled tasks, relisting and the other alerts are stopped until it is back. | Tech team, immediately. |
| `[WARNING] Relister server disk 8x% full` | Disk at 80%+. | Tech team: free space soon. |
| `[CRITICAL] Relister server disk 9x% full` | Disk at 90%+; the server can stop writing at 100%. | Tech team, immediately. |
| `[ALERT] Relister server memory low` | Under 300 MB free for 10 minutes. | Tech team: check containers, restart if needed. |
| `[ALERT] Flashpost email error 403: sending suspended` | Flashpost has suspended sending. Dealer emails, invoices and most alerts are not going out. This email arrives via Amazon SES, not Flashpost. | Tech team / Kaz: check the Flashpost account. |
| `[ALERT] Flashpost email error 422: recipient suppressed` | Flashpost refuses one address (bounced or unsubscribed); the email in the body was not delivered. Sent via Amazon SES. | Kaz → dealer if it is a dealer address (confirm their email); tech team if it is ours. |
| `[ALERT] RDS backups behind for sydney / melbourne database` | The database's latest restorable time is over an hour old; point-in-time recovery would lose everything after it. | Tech team: check RDS automated backups and cross-region replication. |
| `[ALERT] RDS backup check failed for <db> database` | The monitor could not read the backup status at all (credentials, identifier or region wrong). | Tech team: fix `RDS_MONITOR_*` in `.env` (see docs/RDS_MONITORING.md). |
| `[ALERT] S3 image upload failing` | Vehicle photos cannot be uploaded to Amazon S3, so listings publish without hosted images or fail. | Tech team: AWS credentials, bucket policy, S3 status. |
| `[ALERT] Relister scheduled task did not run: <task>` | A nightly job (Gumtree check, trial expiry, invoices, overage report, log cleanup…) missed its slot by more than 2 hours. | Tech team: check Beat and the worker. |
| `[WARNING] / [CRITICAL] ZenRows credits at 80% / 95%` | Scraping credits nearly used for this billing period. | Tech team / Kaz: top up or upgrade ZenRows. |
| `[WARNING] ZenRows credits projected to run out <date>` | At the current rate credits run out before renewal. | Tech team / Kaz: top up or reduce scraping. |
| `[CRITICAL] ZenRows 402 — out of credits` | ZenRows refused a scraper request. Gumtree, custom-domain and image scraping are failing now. | Tech team / Kaz: top up ZenRows immediately. |
| `[TEST] AutoRelister alert system is working` | Weekly proof that alert emails deliver. | Nobody. If it stops arriving on Mondays, tell the tech team. |
| `[STILL FAILING] …` | The issue above has been open for 24 h+ without a fix. | Same as the original alert. |
| `[RESOLVED] …` | The issue cleared on its own or was fixed. Sent once the check has been healthy for 10 minutes (`ALERT_RESOLVE_GRACE_MINUTES`), so a check that flaps does not email on every run. | Nobody. |
