# 13 · Trace a change with pgAudit

**Incident.** A change ticket asks who created a table and which session inserted into it. Compare pgAudit classes with Oracle Unified Auditing policies. pgAudit writes structured records into PostgreSQL server logs. Log access, retention and transmission are separate operational controls.

## Install on both nodes, enable in the application database

Check `SHOW shared_preload_libraries;` on each node. On **both DB VMs as root**, install the binary first (`apt-get update && apt-get install -y postgresql-19-pgaudit`). Check `apt-cache policy postgresql-19-pgaudit` if no candidate appears. Use the PGDG major matching the running server. Edit the existing preload setting on both; retain pg_stat_statements and any other libraries already present.

```bash
cat > /etc/postgresql/19/main/conf.d/20-observe.conf <<'CONF'
shared_preload_libraries = 'pg_stat_statements,repmgr,pgaudit'
log_line_prefix = '%m [%p] user=%u db=%d app=%a '
CONF
```

Restart **B first**, verify streaming on A, then restart **A** and reconnect. Use `systemctl restart postgresql@19-main` as root. Confirm the full library list on both nodes. In **A psql connected to lab** create the extension **before enabling audit classes** so the DDL event triggers exist.

```sql
CREATE EXTENSION pgaudit;
ALTER DATABASE lab SET pgaudit.log = 'ddl,write';
ALTER DATABASE lab SET pgaudit.log_parameter = off;
```

Start a **new psql session to lab** to pick up the database defaults. Record the PID so you can select the right records even if other sessions write at the same time.

```sql
SET application_name = 'audit-ticket-013';
SHOW pgaudit.log;
SELECT pg_backend_pid();
CREATE TABLE orders.audit_ticket_013 (id integer PRIMARY KEY);
INSERT INTO orders.audit_ticket_013 VALUES (13);
SELECT * FROM orders.audit_ticket_013;
DROP TABLE orders.audit_ticket_013;
```

On **A as root** use `pg_lsclusters` to locate the log. With the course defaults:

```bash
grep -F 'audit-ticket-013' /var/log/postgresql/postgresql-19-main.log | grep 'AUDIT:' | tail -20
```

Find DDL/CREATE TABLE, WRITE/INSERT and DDL/DROP TABLE under the recorded user, database, PID and application name. The read class was excluded. If the file is empty, check `SHOW log_destination;`, `SHOW logging_collector;`, `SELECT pg_current_logfile();` and the unit's journal to locate the active sink.

## Scope the policy

In a fresh psql session use `SHOW pgaudit.log;` in lab, then `\c postgres` and repeat. Explain the scope difference. SQL statements themselves may contain sensitive literals even with parameter logging off. Restrict log readers and estimate storage growth from a representative transaction mix before enabling broader classes.

**Pass when** you can trace the two requested operations to their session and explain why SELECT has no audit record under this policy. To end the exercise, connect to lab as postgres and run `ALTER DATABASE lab RESET pgaudit.log;` and `ALTER DATABASE lab RESET pgaudit.log_parameter;`. Reconnect to verify the reset. Keep the extension and library installed for the patching drill. [pgAudit documentation](https://github.com/pgaudit/pgaudit)
