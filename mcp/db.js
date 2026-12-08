// Direct, READ-ONLY Postgres access for the MCP tools in dbTools.js.
//
// Safety, in layers — any one of them alone blocks a write:
//   1. Connect as a read-only database role (MCP_DATABASE_URL; see README for
//      the role: SELECT only, default_transaction_read_only = on).
//   2. Every connection starts read-only, with a statement timeout.
//   3. Every query runs inside BEGIN READ ONLY … ROLLBACK.
//   4. readQuery() refuses anything that is not a single SELECT / WITH statement.
// The tools only ever run the fixed queries in dbTools.js — there is no
// free-form SQL tool.

import pg from 'pg';

const DATABASE_URL = process.env.MCP_DATABASE_URL || '';
const STATEMENT_TIMEOUT_MS = parseInt(process.env.MCP_DB_STATEMENT_TIMEOUT_MS || '15000', 10);

let pool = null;

function getPool() {
  if (!DATABASE_URL) throw new Error('MCP_DATABASE_URL is not set — the database tools are disabled');
  if (!pool) {
    pool = new pg.Pool({
      connectionString: DATABASE_URL,
      max: 3,
      idleTimeoutMillis: 30000,
      connectionTimeoutMillis: 10000,
      application_name: 'relister-mcp-readonly',
      // Applied by Postgres at connection start-up, before any query runs.
      options: `-c default_transaction_read_only=on -c statement_timeout=${STATEMENT_TIMEOUT_MS}`,
    });
    pool.on('error', (err) => console.error('[mcp-db] idle client error:', err.message));
  }
  return pool;
}

const READ_ONLY_SQL = /^\s*(select|with)\b/i;

/** Run one read-only query and return its rows. */
export async function readQuery(sql, params = []) {
  if (!READ_ONLY_SQL.test(sql) || sql.trim().replace(/;$/, '').includes(';')) {
    throw new Error('readQuery only accepts a single SELECT / WITH statement');
  }
  const client = await getPool().connect();
  try {
    await client.query('BEGIN READ ONLY');
    const { rows } = await client.query(sql, params);
    return rows;
  } finally {
    await client.query('ROLLBACK').catch(() => {});
    client.release();
  }
}
