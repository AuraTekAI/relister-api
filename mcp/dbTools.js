// Read-only MCP tools that query Postgres directly (see db.js for the
// read-only safeguards). Fixed queries only — no free-form SQL.
//
// Table names are Django's defaults (app label + model, case-sensitive, so
// they are double-quoted).

import { z } from 'zod';
import { readQuery } from './db.js';

const T = {
  user: 'accounts_user',
  listing: '"VehicleListing_vehiclelisting"',
  vehicle: '"VehicleListing_vehicle"',
  profile: '"VehicleListing_gumtreeprofilelisting"',
  syncRun: '"VehicleListing_gumtreesyncrun"',
};

const ok = (obj) => ({ content: [{ type: 'text', text: typeof obj === 'string' ? obj : JSON.stringify(obj, null, 2) }] });
const fail = (msg) => ({ isError: true, content: [{ type: 'text', text: `❌ ${msg}` }] });

const TITLE_SQL = "concat_ws(' ', v.year, v.make, v.model, v.variant)";

/** Resolve a dealer given as user_id or email. Throws if not found. */
async function findDealer(dealer) {
  const s = String(dealer).trim();
  const rows = /^\d+$/.test(s)
    ? await readQuery(`SELECT id, email, dealership_name FROM ${T.user} WHERE id = $1`, [parseInt(s, 10)])
    : await readQuery(`SELECT id, email, dealership_name FROM ${T.user} WHERE lower(email) = lower($1)`, [s]);
  if (!rows.length) throw new Error(`dealer not found: ${s}`);
  return rows[0];
}

// ── Gumtree ⇄ database comparison ────────────────────────────────────────────
// Same rules as src/VehicleListing/gumtree_reconciliation.py:
// - ads are matched by their exact Gumtree id (list_id), never by title;
// - the Gumtree ad set is the last SUCCESSFUL sync run ('success' / 'empty');
// - a FAILED sync is never read as "no ads" — it is flagged instead;
// - gumtree_total == matched_in_db + missing_from_db.

async function compareOneDealer(user) {
  const [lastRun] = await readQuery(
    `SELECT outcome, source, fetched_count, http_status, error_detail, created_at
       FROM ${T.syncRun} WHERE user_id = $1 ORDER BY created_at DESC LIMIT 1`, [user.id]);
  const [lastSuccess] = await readQuery(
    `SELECT returned_list_ids, fetched_count, created_at
       FROM ${T.syncRun} WHERE user_id = $1 AND outcome IN ('success', 'empty')
      ORDER BY created_at DESC LIMIT 1`, [user.id]);
  const dbRows = await readQuery(
    `SELECT vl.id, vl.list_id, vl.status, vl.sales, ${TITLE_SQL} AS title
       FROM ${T.listing} vl LEFT JOIN ${T.vehicle} v ON v.id = vl.vehicle_id
      WHERE vl.user_id = $1 AND vl.seller_profile_id IS NOT NULL AND vl.seller_profile_id <> ''`, [user.id]);

  const lastRunFailed = lastRun?.outcome === 'failed';
  const gumtreeKnown = Boolean(lastSuccess);
  const gumtreeIds = new Set((lastSuccess?.returned_list_ids || []).map(String));
  const dbById = new Map(dbRows.filter((r) => r.list_id != null).map((r) => [String(r.list_id), r]));

  const missingFromDb = [...gumtreeIds].filter((id) => !dbById.has(id)).sort().map((id) => ({
    list_id: id,
    reason: lastRunFailed ? 'SYNC_FAILURE' : 'UNKNOWN',
    reason_detail: lastRunFailed
      ? 'Last sync failed — cannot confirm why this ad has no database record'
      : 'Returned by the last successful sync but no database record exists',
  }));

  const noLongerOnGumtree = !gumtreeKnown ? [] : [...dbById.keys()].filter((id) => !gumtreeIds.has(id)).sort().map((id) => {
    const r = dbById.get(id);
    const status = (r.status || '').trim();
    const markedSold = ['sold', 'deleted', 'failed_deletion'].includes(status.toLowerCase()) || r.sales;
    return {
      list_id: id,
      listing_id: r.id,
      title: r.title || null,
      db_status: status || null,
      sales: r.sales,
      reason: lastRunFailed ? 'SYNC_FAILURE' : 'SOLD_OR_REMOVED',
      reason_detail: lastRunFailed
        ? 'Last sync failed — "removed from Gumtree" is based on the last successful sync and may be stale'
        : (markedSold ? `No longer on Gumtree; database status = "${status || 'sold'}"`
          : `No longer on Gumtree while database status = "${status}" (not yet marked sold)`),
    };
  });

  const matched = [...gumtreeIds].filter((id) => dbById.has(id)).length;
  return {
    user_id: user.id,
    email: user.email,
    dealership: user.dealership_name,
    sync: {
      last_run: lastRun || null,
      last_success_at: lastSuccess?.created_at || null,
      note: !gumtreeKnown ? 'No successful Gumtree sync on record — totals cannot be computed.'
        : (lastRunFailed ? 'Last sync FAILED — showing the last successful sync; results may be stale.' : null),
    },
    summary: {
      gumtree_total: gumtreeKnown ? gumtreeIds.size : null,
      database_total: dbById.size,
      matched_in_db: matched,
      missing_from_db: missingFromDb.length,
      no_longer_on_gumtree: noLongerOnGumtree.length,
      reconciles: gumtreeKnown ? gumtreeIds.size === matched + missingFromDb.length : null,
    },
    missing_from_db: missingFromDb,
    no_longer_on_gumtree: noLongerOnGumtree,
  };
}

const ALL_DEALERS_SQL = `
WITH dealers AS (
  SELECT DISTINCT user_id FROM ${T.profile} WHERE user_id IS NOT NULL
),
last_run AS (
  SELECT DISTINCT ON (user_id) user_id, outcome, http_status, error_detail, created_at
    FROM ${T.syncRun} ORDER BY user_id, created_at DESC
),
last_success AS (
  SELECT DISTINCT ON (user_id) user_id, returned_list_ids, created_at
    FROM ${T.syncRun} WHERE outcome IN ('success', 'empty') ORDER BY user_id, created_at DESC
),
gt AS (
  SELECT DISTINCT ls.user_id, ids.list_id
    FROM last_success ls
    CROSS JOIN LATERAL jsonb_array_elements_text(
      CASE WHEN jsonb_typeof(ls.returned_list_ids::jsonb) = 'array' THEN ls.returned_list_ids::jsonb ELSE '[]'::jsonb END
    ) AS ids(list_id)
),
db AS (
  SELECT DISTINCT user_id, list_id::text AS list_id FROM ${T.listing}
   WHERE seller_profile_id IS NOT NULL AND seller_profile_id <> '' AND list_id IS NOT NULL
)
SELECT u.id AS user_id, u.email, u.dealership_name AS dealership,
       lr.outcome AS last_run_outcome, lr.created_at AS last_run_at,
       lr.http_status AS last_run_http_status, lr.error_detail AS last_run_error,
       ls.created_at AS last_success_at,
       CASE WHEN ls.user_id IS NULL THEN NULL
            ELSE (SELECT count(*) FROM gt WHERE gt.user_id = u.id) END AS gumtree_total,
       (SELECT count(*) FROM db WHERE db.user_id = u.id) AS database_total,
       (SELECT count(*) FROM gt JOIN db ON db.user_id = gt.user_id AND db.list_id = gt.list_id
         WHERE gt.user_id = u.id) AS matched_in_db,
       (SELECT count(*) FROM gt WHERE gt.user_id = u.id
           AND NOT EXISTS (SELECT 1 FROM db WHERE db.user_id = gt.user_id AND db.list_id = gt.list_id)) AS missing_from_db,
       CASE WHEN ls.user_id IS NULL THEN 0
            ELSE (SELECT count(*) FROM db WHERE db.user_id = u.id
                    AND NOT EXISTS (SELECT 1 FROM gt WHERE gt.user_id = db.user_id AND gt.list_id = db.list_id)) END AS no_longer_on_gumtree
  FROM dealers d
  JOIN ${T.user} u ON u.id = d.user_id
  LEFT JOIN last_run lr ON lr.user_id = u.id
  LEFT JOIN last_success ls ON ls.user_id = u.id
 ORDER BY u.id`;

async function compareAllDealers(onlyIssues) {
  const rows = (await readQuery(ALL_DEALERS_SQL)).map((r) => {
    const n = (x) => (x == null ? null : Number(x));
    const row = {
      ...r,
      gumtree_total: n(r.gumtree_total),
      database_total: n(r.database_total),
      matched_in_db: n(r.matched_in_db),
      missing_from_db: n(r.missing_from_db),
      no_longer_on_gumtree: n(r.no_longer_on_gumtree),
    };
    row.has_issue = Boolean(row.missing_from_db || row.no_longer_on_gumtree
      || row.last_run_outcome === 'failed' || row.gumtree_total == null);
    return row;
  });
  const dealers = (onlyIssues ? rows.filter((r) => r.has_issue) : rows)
    .sort((a, b) => ((b.missing_from_db || 0) + (b.no_longer_on_gumtree || 0))
      - ((a.missing_from_db || 0) + (a.no_longer_on_gumtree || 0)) || a.user_id - b.user_id);
  return { count: dealers.length, with_issues: rows.filter((r) => r.has_issue).length, dealers };
}

/** Register the read-only database tools on a McpServer instance. */
export function registerDbTools(server) {
  server.tool('list_dealer_vehicles',
    "Every car a dealer has in the DATABASE (read live from Postgres, not the extension's Facebook snapshot): status, sold flag, Gumtree ad id, linked Gumtree profile, Facebook id, photo count. Shows rows the extension filters out or never sees. Read-only.",
    {
      dealer: z.string().describe('user_id or email'),
      status: z.string().optional().describe('only this status, e.g. pending, completed, sold, failed'),
      title_contains: z.string().optional(),
    },
    async ({ dealer, status, title_contains }) => {
      try {
        const user = await findDealer(dealer);
        const vehicles = await readQuery(
          `SELECT vl.id AS listing_id, vl.list_id, ${TITLE_SQL} AS title, vl.price, v.mileage,
                  vl.status, vl.sales,
                  CASE WHEN jsonb_typeof(vl.images::jsonb) = 'array' THEN jsonb_array_length(vl.images::jsonb) ELSE 0 END AS images,
                  vl.facebook_listing_id, vl.listed_on,
                  vl.gumtree_profile_id, gp.url AS gumtree_profile_url, vl.seller_profile_id,
                  vl.url, vl.created_at, vl.updated_at
             FROM ${T.listing} vl
             LEFT JOIN ${T.vehicle} v ON v.id = vl.vehicle_id
             LEFT JOIN ${T.profile} gp ON gp.id = vl.gumtree_profile_id
            WHERE vl.user_id = $1
              AND ($2::text IS NULL OR lower(vl.status) = lower($2))
              AND ($3::text IS NULL OR ${TITLE_SQL} ILIKE '%' || $3 || '%')
            ORDER BY vl.updated_at DESC`,
          [user.id, status || null, title_contains || null]);
        const byStatus = {};
        for (const v of vehicles) byStatus[v.status || 'none'] = (byStatus[v.status || 'none'] || 0) + 1;
        return ok({
          user_id: user.id, email: user.email, dealership: user.dealership_name,
          count: vehicles.length, by_status: byStatus,
          sold_flag_count: vehicles.filter((v) => v.sales).length,
          vehicles,
        });
      } catch (e) { return fail(e.message); }
    });

  server.tool('get_gumtree_check_history',
    "A dealer's Gumtree check history from the database, newest first: every successful, empty and failed check with the number of ads returned, HTTP status and the exact rejection error. Read-only.",
    {
      dealer: z.string().describe('user_id or email'),
      outcome: z.enum(['success', 'empty', 'failed']).optional(),
      limit: z.number().int().min(1).max(500).optional().describe('default 50'),
    },
    async ({ dealer, outcome, limit = 50 }) => {
      try {
        const user = await findDealer(dealer);
        const totals = { success: 0, empty: 0, failed: 0 };
        for (const r of await readQuery(
          `SELECT outcome, count(*) AS n FROM ${T.syncRun} WHERE user_id = $1 GROUP BY outcome`, [user.id])) {
          totals[r.outcome] = Number(r.n);
        }
        const runs = await readQuery(
          `SELECT id, created_at, outcome, source, fetched_count, http_status, error_detail, seller_profile_id
             FROM ${T.syncRun}
            WHERE user_id = $1 AND ($2::text IS NULL OR outcome = $2)
            ORDER BY created_at DESC LIMIT $3`,
          [user.id, outcome || null, limit]);
        return ok({ user_id: user.id, email: user.email, dealership: user.dealership_name, totals, count: runs.length, runs });
      } catch (e) { return fail(e.message); }
    });

  server.tool('compare_gumtree_vs_db',
    "Gumtree ads vs database records, read live from Postgres. With a dealer: which Gumtree ads (from the last successful check) have no database record, which database records are no longer on Gumtree, each with a reason, plus the last check's outcome. Without a dealer: an all-dealers summary, worst first. Read-only.",
    {
      dealer: z.string().optional().describe('user_id or email; omit for the all-dealers view'),
      only_issues: z.boolean().optional().describe('all-dealers view: hide dealers with no differences'),
    },
    async ({ dealer, only_issues = false }) => {
      try {
        if (dealer) return ok(await compareOneDealer(await findDealer(dealer)));
        return ok(await compareAllDealers(only_issues));
      } catch (e) { return fail(e.message); }
    });
}
