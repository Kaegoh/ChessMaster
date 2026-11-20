"""Build the single-file setup scripts from the migrations and verify them.

Writes database/setup/postgres_setup.sql and database/setup/mongo_setup.js, which create the final
schema in one step. The migrations stay the source of truth: after a schema change, add a migration
and rerun this script.

How it works:
  1. Apply every migration to scratch databases.
  2. Dump the resulting schema (pg_dump for PostgreSQL, collection options and indexes for MongoDB).
  3. Apply the generated files to a second pair of scratch databases and check that both schemas match.

The scratch databases are created by this script and dropped at the end. It refuses to run if one
of them already exists, so no existing database is touched.

Usage (needs a PostgreSQL role that can create databases, local socket by default):
  python database/setup/build_setup.py
  python database/setup/build_setup.py --admin-dsn "host=localhost user=postgres dbname=postgres"
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PG_MIGRATIONS = ROOT / 'database' / 'postgres' / 'migrations'
MONGO_MIGRATIONS = ROOT / 'database' / 'mongodb' / 'migrations'
OUT_DIR = ROOT / 'database' / 'setup'
SCRATCH = ('cm_setup_from_migrations', 'cm_setup_from_file')


def run(cmd, stdin=None):
    """Run a command and return stdout, failing loudly on error."""
    res = subprocess.run(cmd, input=stdin, capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit(f'Command failed: {cmd[0]} {cmd[-1]}\n{res.stderr.strip()}')
    return res.stdout


def dsn_for(admin_dsn, dbname):
    """Replace the dbname in a key=value DSN."""
    parts = [p for p in admin_dsn.split() if not p.startswith('dbname=')]
    return ' '.join(parts + [f'dbname={dbname}'])


def psql(dsn, sql=None, file=None):
    cmd = ['psql', '-X', '-q', '-At', '-v', 'ON_ERROR_STOP=1', '-d', dsn]
    cmd += ['-f', str(file)] if file else ['-c', sql]
    return run(cmd)


def mongosh(uri, script=None, file=None):
    cmd = ['mongosh', uri, '--quiet']
    cmd += ['--file', str(file)] if file else ['--eval', script]
    return run(cmd)


# Schema dump and cleanup

def pg_schema(dsn):
    """Schema only dump with ownership, privileges and restore keys removed."""
    out = run(['pg_dump', '--schema-only', '--no-owner', '--no-privileges', '-d', dsn])
    return '\n'.join(l for l in out.splitlines() if not re.match(r'\\(un)?restrict ', l))


def pg_data_steps(dsn):
    """REFRESH and setval statements from a full dump, in pg_dump dependency order."""
    out = run(['pg_dump', '--no-owner', '--no-privileges', '-d', dsn])
    keep = [l for l in out.splitlines()
            if l.startswith('REFRESH MATERIALIZED VIEW') or l.startswith('SELECT pg_catalog.setval(')]
    return keep


def tidy(schema):
    """Drop pg_dump banner comments and repeated blank lines for readability."""
    lines, skip = [], False
    for l in schema.splitlines():
        if l.startswith('-- Name: ') or l.startswith('-- PostgreSQL database dump') or l.startswith('-- Dumped '):
            skip = True
        if l.strip() == '--':
            continue
        if skip and l.startswith('-- '):
            continue
        skip = False
        lines.append(l)
    text = re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip()
    return text


def pg_state(dsn):
    """Matview population and sequence state, compared after the schema dump."""
    return psql(dsn, "SELECT 'mv ' || matviewname || ' ' || ispopulated FROM pg_matviews "
                     "UNION ALL SELECT 'seq ' || sequencename || ' ' || coalesce(last_value::text, 'null') "
                     "FROM pg_sequences ORDER BY 1")


INVENTORY_SQL = r"""
SELECT 'rel|' || c.relname || '|' || c.relkind::text
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public'
UNION ALL
SELECT 'col|' || c.relname || '|' || a.attname || '|' || format_type(a.atttypid, a.atttypmod) || '|' || a.attnotnull::text
       || '|' || coalesce(pg_get_expr(d.adbin, d.adrelid), '')
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
 WHERE n.nspname = 'public' AND a.attnum > 0 AND NOT a.attisdropped
UNION ALL
SELECT 'con|' || conrelid::regclass || '|' || conname || '|' || contype::text || '|' || condeferrable::text || condeferred::text
       || '|' || pg_get_constraintdef(oid)
  FROM pg_constraint WHERE connamespace = 'public'::regnamespace
UNION ALL
SELECT 'idx|' || indexname || '|' || indexdef FROM pg_indexes WHERE schemaname = 'public'
UNION ALL
SELECT 'trg|' || tgname || '|' || pg_get_triggerdef(t.oid)
  FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
 WHERE c.relnamespace = 'public'::regnamespace AND NOT t.tgisinternal
UNION ALL
SELECT 'fn|' || proname || '|' || pg_get_function_identity_arguments(oid) || '|' || md5(prosrc)
       || '|' || coalesce(array_to_string(proconfig, ','), '')
  FROM pg_proc WHERE pronamespace = 'public'::regnamespace
"""


def pg_inventory(dsn):
    """Catalogue inventory with parentheses and spaces removed from definitions.

    A dump and restore can reprint an expression with different parentheses or an added alias,
    so definitions are compared without parentheses and whitespace. View bodies are covered by
    their columns and types.
    """
    rows = psql(dsn, INVENTORY_SQL).splitlines()
    return sorted(re.sub(r'[()\s]', '', r) for r in rows) + pg_state(dsn).splitlines()


# MongoDB export of collections and indexes

MONGO_EXPORT = r'''
const out = db.getCollectionInfos({type: "collection"}).sort((a, b) => a.name < b.name ? -1 : 1).map((c) => {
  const opts = {};
  for (const k of ["validator", "validationLevel", "validationAction"]) if (c.options[k] !== undefined) opts[k] = c.options[k];
  const idx = db.getCollection(c.name).getIndexes().filter((i) => i.name !== "_id_")
    .sort((a, b) => a.name < b.name ? -1 : 1).map((i) => { const s = Object.assign({}, i); delete s.v; return s; });
  return {name: c.name, options: opts, indexes: idx};
});
print(EJSON.stringify(out, null, 2, {relaxed: false}));
'''


def mongo_export(uri):
    return json.loads(mongosh(uri, MONGO_EXPORT))


def mongo_script(collections):
    """mongosh script that creates every collection with its validator and indexes."""
    body = json.dumps(collections, indent=2)
    return f'''// ChessMaster MongoDB setup: every collection with its validator and indexes, in one step.
// Generated by database/setup/build_setup.py from MongoDB migrations 001 to {last_number(MONGO_MIGRATIONS)}. Do not edit by hand:
// change the schema with a new migration, then rerun the builder.
// Run on an empty database: mongosh "mongodb://localhost:27017/chessmaster" --file database/setup/mongo_setup.js

const collections = EJSON.parse(JSON.stringify({body}), {{relaxed: false}});

// Refuse to run over existing collections
for (const c of collections) {{
  if (db.getCollectionNames().includes(c.name)) {{
    throw new Error(`Collection ${{c.name}} already exists. This script is for an empty database.`);
  }}
}}

// Create collections, then their indexes
for (const c of collections) {{
  const created = db.createCollection(c.name, c.options);
  if (!created.ok) throw new Error(`Could not create ${{c.name}}: ${{JSON.stringify(created)}}`);
  if (c.indexes.length) {{
    const built = db.runCommand({{createIndexes: c.name, indexes: c.indexes}});
    if (!built.ok) throw new Error(`Could not index ${{c.name}}: ${{JSON.stringify(built)}}`);
  }}
}}
print(`Created ${{collections.length}} collections.`);
'''


def last_number(folder):
    return sorted(p.name[:3] for p in folder.glob('0*'))[-1]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--admin-dsn', default='dbname=postgres',
                    help='PostgreSQL DSN for a role that can create databases (default: local socket)')
    ap.add_argument('--mongo-uri', default='mongodb://localhost:27017')
    args = ap.parse_args()

    for tool in ('psql', 'pg_dump', 'mongosh'):
        if not shutil.which(tool):
            sys.exit(f'{tool} not found on PATH')

    # Refuse to touch existing databases
    existing_pg = set(psql(args.admin_dsn, 'SELECT datname FROM pg_database').split())
    existing_mongo = set(mongosh(args.mongo_uri, 'db.adminCommand({listDatabases: 1, nameOnly: true})'
                                 '.databases.map((d) => d.name).join(" ")').split())
    clash = [n for n in SCRATCH if n in existing_pg or n in existing_mongo]
    if clash:
        sys.exit(f'Scratch database already exists: {", ".join(clash)}. Drop it by hand after checking it.')

    src_pg, file_pg = (dsn_for(args.admin_dsn, n) for n in SCRATCH)
    src_mongo, file_mongo = (f'{args.mongo_uri.rstrip("/")}/{n}' for n in SCRATCH)
    created_pg, created_mongo = [], []
    try:
        # 1. Apply migrations
        for name in SCRATCH:
            psql(args.admin_dsn, f'CREATE DATABASE {name}')
            created_pg.append(name)
        created_mongo.extend(SCRATCH)
        for f in sorted(PG_MIGRATIONS.glob('0*.sql')):
            psql(src_pg, file=f)
        for f in sorted(MONGO_MIGRATIONS.glob('0*.js')):
            mongosh(src_mongo, file=f)

        # 2. Generate the setup files
        pg_last = last_number(PG_MIGRATIONS)
        header = (f'-- ChessMaster PostgreSQL setup: the complete schema in one step.\n'
                  f'-- Generated by database/setup/build_setup.py from migrations 001 to {pg_last}. Do not edit by hand:\n'
                  f'-- change the schema with a new migration, then rerun the builder.\n'
                  f'-- Run on an empty database as its owner:\n'
                  f'--   psql -h localhost -U chessmaster_app -d chessmaster -v ON_ERROR_STOP=1 -f database/setup/postgres_setup.sql\n')
        steps = pg_data_steps(src_pg)
        # Silent equivalents of the SELECT statements so psql prints no result rows
        setvals = [s[len('SELECT '):] for s in steps if s.startswith('SELECT ')]
        refreshes = [s for s in steps if s.startswith('REFRESH ')]
        tail = ('\n-- Set sequences and populate the empty materialised views as the migrations leave them\n'
                'DO $$\nBEGIN\n' + ''.join(f'    PERFORM {s}\n' for s in setvals) + 'END\n$$;\n'
                + '\n'.join(refreshes))
        schema = tidy(pg_schema(src_pg)).replace(
            "SELECT pg_catalog.set_config('search_path', '', false);", "SET search_path = '';")
        sql = header + '\nBEGIN;\n\n' + schema + '\n' + tail + '\n\nCOMMIT;\n'
        (OUT_DIR / 'postgres_setup.sql').write_text(sql)
        collections = mongo_export(src_mongo)
        (OUT_DIR / 'mongo_setup.js').write_text(mongo_script(collections))

        # 3. Apply the files to fresh databases and compare
        psql(file_pg, file=OUT_DIR / 'postgres_setup.sql')
        mongosh(file_mongo, file=OUT_DIR / 'mongo_setup.js')
        problems = []
        a, b = pg_inventory(src_pg), pg_inventory(file_pg)
        if a != b:
            diff = sorted(set(a) ^ set(b))[:10]
            problems.append('PostgreSQL schema differs: ' + '; '.join(diff))
        if mongo_export(src_mongo) != mongo_export(file_mongo):
            problems.append('MongoDB collections or indexes differ')
        if problems:
            sys.exit('Verification failed: ' + '; '.join(problems))
        tables = psql(file_pg, "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'").strip()
        print(json.dumps({'postgres_setup.sql': f'matches migrations 001 to {pg_last} ({tables} tables)',
                          'mongo_setup.js': f'matches migrations 001 to {last_number(MONGO_MIGRATIONS)} '
                                            f'({len(collections)} collections)'}, indent=2))
    finally:
        # Drop only the scratch databases this run created
        for name in created_pg:
            psql(args.admin_dsn, f'DROP DATABASE IF EXISTS {name}')
        for name in created_mongo:
            mongosh(f'{args.mongo_uri.rstrip("/")}/{name}', 'db.dropDatabase()')


if __name__ == '__main__':
    main()
