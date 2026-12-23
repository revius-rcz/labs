# 14 · Prove least privilege and transport properties

**Task.** Give a reporting login read access to existing and future orders tables. Prove that a write fails. A NOLOGIN role is useful for grouping privileges, much like an Oracle role. Object ownership conveys additional powers, so the reporting login must never own the application schema.

## Grant access under the correct creator

On **A in lab as postgres** run:

```sql
CREATE ROLE orders_read NOLOGIN;
CREATE ROLE report_login LOGIN;
GRANT orders_read TO report_login;
GRANT USAGE ON SCHEMA orders TO orders_read;
GRANT SELECT ON ALL TABLES IN SCHEMA orders TO orders_read;
ALTER DEFAULT PRIVILEGES FOR ROLE orders_owner IN SCHEMA orders
  GRANT SELECT ON TABLES TO orders_read;
SET ROLE orders_owner;
CREATE TABLE orders.daily_total (day date PRIMARY KEY, total numeric);
INSERT INTO orders.daily_total VALUES (CURRENT_DATE, 100);
RESET ROLE;
ALTER ROLE report_login IN DATABASE lab SET search_path = pg_catalog, orders;
```

Set `\password report_login` interactively. On **A in a new shell** run `psql -X -h 127.0.0.1 -U report_login -W -d lab`. The existing localhost SCRAM rule should match. Run these statements separately:

```sql
SELECT session_user, current_user, current_schemas(true);
SELECT * FROM orders.daily_total;
SELECT has_table_privilege(current_user,'orders.daily_total','SELECT') AS may_read,
       has_table_privilege(current_user,'orders.daily_total','INSERT') AS may_insert;
INSERT INTO orders.daily_total VALUES (CURRENT_DATE+1, 200);
```

Expect one row, true/false, then permission denied (42501). As admin, run `\ddp` and `\dp orders.daily_total`. Create a second table as postgres in the same schema inside a transaction, check has_table_privilege for report_login and roll back. The default grant applies to objects created by orders_owner. It is not inherited by a different creator just because the schema has that owner.

## Verify the network boundary

On **pg-edge** source `/etc/lab-nodes.env` and connect **directly to A** with the application's password using the first command. Check TLS inside the resulting session, then exit. Try the second command as a separate connection.

```bash
psql "host=$A dbname=lab user=orders_app sslmode=require" -W \
  -c 'SELECT ssl,version,cipher FROM pg_stat_ssl WHERE pid=pg_backend_pid()'
psql "host=$A dbname=lab user=orders_app sslmode=disable" -W -c 'SELECT 1'
```

Expect an encrypted session followed by an HBA rejection on the fresh course configuration. If plaintext succeeds, inspect earlier host records and any extra private-network rules on A. The pool in lesson 9 has two legs. The application connects locally on pg-edge, and PgBouncer requires TLS on its connection through HAProxy to PostgreSQL. pg_stat_ssl on A describes the latter leg. For clients outside the trusted VM, configure TLS on the client-facing listener as well. To authenticate the server identity, provision a trusted CA and a certificate whose SAN matches the chosen hostname, then use sslmode=verify-full and sslrootcert on the validating client.

## Inspect administrative exposure

```sql
SELECT rolname, rolsuper, rolcreaterole, rolreplication, rolcanlogin
FROM pg_roles WHERE rolname IN ('postgres','repmgr','orders_app','orders_owner','report_login');
SELECT has_schema_privilege('report_login','orders','CREATE'),
       has_schema_privilege('orders_app','public','CREATE');
```

Run these as admin and account for every true value. On this fresh lab both schema CREATE checks should be false. Upgraded clusters can retain older public schema grants. A schema on search_path should have trusted creators. The repmgr superuser, its passfile and its SSH key represent administrative access. Protect them separately from the application and reporting credentials.

**Pass when** you can demonstrate both a working report and a denied write as the real login, and identify which endpoint verified encryption. [Privileges](https://www.postgresql.org/docs/19/ddl-priv.html) · [libpq TLS verification](https://www.postgresql.org/docs/19/libpq-ssl.html)
