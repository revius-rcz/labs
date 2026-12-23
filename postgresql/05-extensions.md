# 05 · Install and inspect extensions

**Task.** Enable a similarity search for support staff, then prepare statement statistics for the performance lab. Extension files belong to a server installation. SQL objects are registered per database. A library that asks for shared memory must also be loaded at server start. These are separate deployment steps, unlike treating an Oracle component as a single installation.

## Check availability and scope

In lab, as postgres:

```sql
SELECT name, default_version, installed_version
FROM pg_available_extensions WHERE name IN ('pg_trgm','pg_stat_statements');
CREATE EXTENSION pg_trgm;
SELECT similarity('Customer 120', 'Custmer 120');
SELECT extname, extversion FROM pg_extension ORDER BY 1;
```

If either control file is absent, check `dpkg -S '*/extension/pg_trgm.control'` and `apt-cache show postgresql-19` as root. Install the matching PGDG server/contrib files for major 19 before continuing. From psql use `\c postgres` and `\dx`. Explain why pg_trgm is missing there. Return with `\c lab`.

## Load statement statistics

Check `SHOW shared_preload_libraries;` first. The fresh recipe has an empty list. If yours already contains entries, carry those entries forward in each assignment to this setting. On pg-a as root:

```bash
cat > /etc/postgresql/19/main/conf.d/20-observe.conf <<'CONF'
shared_preload_libraries = 'pg_stat_statements'
CONF
systemctl restart postgresql@19-main
```

Reconnect to lab. An existing ALTER SYSTEM override takes precedence over conf.d. If the library is absent after restart, use the source inspection from lesson 1.

```sql
SHOW shared_preload_libraries;
CREATE EXTENSION pg_stat_statements;
SELECT count(*) FROM orders.purchase;
SELECT calls, query FROM pg_stat_statements
WHERE query LIKE 'SELECT count(*) FROM orders.purchase%' ORDER BY calls DESC;
SELECT extname, extversion FROM pg_extension WHERE extname LIKE 'pg_%';
```

**Pass when** you can show a query counter, identify the installed extension version and explain the different results from `\dx` in lab and postgres. On both future HA nodes the library files must exist on disk even though physical replication copies their SQL catalogs. [Extension packaging](https://www.postgresql.org/docs/19/extend-extensions.html) · [pg_stat_statements](https://www.postgresql.org/docs/19/pgstatstatements.html)
