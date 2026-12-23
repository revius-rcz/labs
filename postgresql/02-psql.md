# 02 · Use psql at the console and in a job

**Task.** Produce an inventory you could attach to a shift handover, then demonstrate how a failed SQL statement affects the next statement in the same transaction. Think of SQL*Plus scripts and WHENEVER SQLERROR.

## Explore the session

In psql run these lines one at a time. Backslash commands are interpreted by the client and end at the newline.

```psql
\conninfo
\l
\dn+
\du
\dtS pg_catalog.pg_database
\d+ pg_catalog.pg_database
\timing on
\x auto
\h CREATE INDEX
\?
```

Use `\pset pager off` for a long listing. Compare `\d+` with DESCRIBE. Use `\i path/to/file.sql` to run a saved script. To see the catalog queries behind the inventory, try `psql -X -E -d lab -c '\dn'` at the postgres shell.

## Parameterize a script

In the **postgres shell** create a file and run it twice, changing the requested database.

```bash
cat > ~/inventory.sql <<'SQL'
SELECT datname, pg_size_pretty(pg_database_size(oid)) AS size
FROM pg_database WHERE datname = :'target';
SQL
psql -X -v ON_ERROR_STOP=1 -v target=lab -d lab -f ~/inventory.sql
psql -X -v ON_ERROR_STOP=1 -v target=postgres -d lab -f ~/inventory.sql
```

Expect one row per invocation. The SQL-literal form `:'target'` supplies quoting. The identifier form is `:"target"`. To generate CSV, repeat the first call with `--csv -o ~/inventory.csv`, then read the file.

## Recover from an error

At the **interactive psql prompt**, enter one command at a time.

```sql
BEGIN;
SELECT 1 / 0;
SELECT current_database();
ROLLBACK;
SELECT current_database();
```

The division fails and the next statement reports an aborted transaction (SQLSTATE 25P02). ROLLBACK restores the session. In a new transaction, try establishing a SAVEPOINT before the division and using ROLLBACK TO SAVEPOINT afterward.

In the **postgres shell** run a failing batch and inspect the exit code immediately.

```bash
psql -X -v ON_ERROR_STOP=1 -d lab -f - <<'SQL'
SELECT 1 / 0;
SELECT 'reached the end';
SQL
echo "$?"
```

**Pass when** the script stops before the second SELECT and returns 3. Explain how you would prevent partial commits in a multi-statement deployment script whose commands all support transactions (`psql -1 -v ON_ERROR_STOP=1 -f …`). [psql reference](https://www.postgresql.org/docs/19/app-psql.html)
