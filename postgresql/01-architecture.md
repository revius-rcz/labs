# 01 · Identify the instance and change a setting

**Incident.** A colleague edited a configuration file and restarted a client, but the parameter looks unchanged. Establish which server, file and setting scope you are observing.

In Oracle, an instance owns an SGA and background processes. Here one postmaster and its children serve a **database cluster** (one data directory containing multiple databases). Each connection selects one database. Schemas live inside it. Roles, WAL and physical recovery span the cluster. In this course “HA cluster” later means several servers running physical copies of that data.

## Locate the session

In psql run the following and leave the session open.

```sql
SELECT version(), current_database(), current_user, pg_backend_pid();
SHOW data_directory;
SHOW config_file;
SHOW hba_file;
SELECT backend_type, count(*) FROM pg_stat_activity GROUP BY 1 ORDER BY 1;
SELECT datname, pg_size_pretty(pg_database_size(datname))
FROM pg_database WHERE datallowconn ORDER BY datname;
```

In a second root shell run `pg_lsclusters`, `ps -C postgres -o pid,ppid,cmd --forest` and `ls /var/lib/postgresql/19/main`. Match the PID in the first query to its parent. Locate the checkpointer, WAL writer and background writer. Inspect `base`, `global`, `pg_wal` and `pg_tblspc`. Map WAL to redo and checkpoints to flushing dirty pages. PostgreSQL keeps older row versions in table storage for MVCC. VACUUM later makes dead space reusable.

## Trace a parameter to its source

```sql
SELECT name, setting, unit, context, source, sourcefile, pending_restart
FROM pg_settings
WHERE name IN ('work_mem','shared_buffers','log_min_duration_statement');
BEGIN;
SET LOCAL work_mem = '12MB';
SHOW work_mem;
ROLLBACK;
SHOW work_mem;
```

Record both values. A sort or hash operation can get its own memory allocation, so multiplying work_mem only by the number of sessions can underestimate usage. Compare `SET LOCAL` with an Oracle session setting, paying attention to the transaction boundary here.

In the fresh lab, practice a cluster-wide reload. First check whether an override already exists. If it does, record its old value and restore that at the end in place of RESET.

```sql
SELECT sourcefile, sourceline, setting FROM pg_file_settings
WHERE name = 'log_min_duration_statement' ORDER BY seqno;
ALTER SYSTEM SET log_min_duration_statement = '750ms';
SELECT pg_reload_conf();
```

In a **new psql session**, run `SHOW log_min_duration_statement;` and inspect its row in pg_settings. Expect 750 ms and a source file ending in `postgresql.auto.conf`. Compare this persistent layer with an SPFILE. Clean up from psql:

```sql
ALTER SYSTEM RESET log_min_duration_statement;
SELECT pg_reload_conf();
SELECT sourcefile, sourceline, error FROM pg_file_settings WHERE error IS NOT NULL;
```

**Pass when** you can show which PID served your query, which file supplied the persistent override and why changing shared_buffers would need a server restart. Its context is `postmaster`. A successful reload request alone does not establish that each setting took effect. [Server configuration](https://www.postgresql.org/docs/19/config-setting.html)
