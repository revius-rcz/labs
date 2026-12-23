# 15 · Rehearse a rolling minor update

**Change request.** Apply a 19.x maintenance release with a short writer interruption and preserve the archive chain. Think of an Oracle RU runbook: inventory, recovery evidence, release notes, change window, service relocation and application acceptance. PostgreSQL minor releases within 19 use the same major data format. A move from 19 to a later major needs a separate migration plan using pg_upgrade, logical replication or dump/restore.

## Capture the go/no-go evidence

Start with A primary, B streaming and the lesson 12 restore evidence. On **both DB nodes as root** refresh the package lists and compare installed and candidate versions:

```bash
apt-get update
packages=(postgresql-19 postgresql-client-19 postgresql-19-repmgr postgresql-19-pgaudit)
dpkg-query -W "${packages[@]}"
apt-cache policy "${packages[@]}"
apt-get -s install --only-upgrade "${packages[@]}"
```

Record the exact candidates on each node. Inspect dependencies and any proposed removals. Choose the same target builds on both before applying a change. Check the target release notes for explicit post-update actions, extension compatibility and any exceptions to mixed-minor physical replication. Keep the mixed-version window short. If the installed packages already equal the candidates, use the same switchover and restart steps as a **rehearsal** and record “no package update available”.

On **A in psql**, capture the running version, extension inventory, outstanding settings, replication and archive status. From pg-edge make a pooled test write with a unique tag.

```sql
SHOW server_version;
SELECT extname, extversion FROM pg_extension ORDER BY 1;
SELECT name FROM pg_settings WHERE pending_restart;
SELECT application_name, state, sync_state, replay_lsn FROM pg_stat_replication;
SELECT last_archived_wal, last_archived_time, failed_count FROM pg_stat_archiver;
```

## Let either writer archive to the same repository

The repository resides on A. In this **VM-online package exercise**, ssh and the repository remain available while PostgreSQL on A restarts. On **B as root** install the same pgBackRest version as A. Source the address file and create B's repository connection. Use the postgres SSH trust from lesson 10. Configuration files in /etc must be maintained on both nodes.

```bash
source /etc/lab-nodes.env
apt-get install -y pgbackrest
install -d -m 755 /etc/pgbackrest
cat > /etc/pgbackrest/pgbackrest.conf <<CONF
[global]
repo1-host=$A
repo1-host-user=postgres
repo1-path=/var/lib/pgbackrest
[orders]
pg1-path=/var/lib/postgresql/19/main
CONF
cat > /etc/postgresql/19/main/conf.d/40-archive.conf <<'CONF'
archive_mode = on
archive_command = 'pgbackrest --stanza=orders archive-push %p'
CONF
runuser -u postgres -- pgbackrest --stanza=orders info
```

Expect the existing backup labels from A. On A as postgres run `pgbackrest --stanza=orders check` and take a fresh backup (`pgbackrest --stanza=orders --type=diff backup`). Save current package versions, copies of the external PostgreSQL, repmgr, pgBackRest and proxy configurations, and the location of the verified off-VM recovery copy. If the repository cannot be reached from B, hold the handoff.

## Patch the standby and move the service

1. On **B root**, use the reviewed `packages` array above. Run `apt-get install --only-upgrade "${packages[@]}"` only if the candidates still match the approved versions. Package scripts may restart the service. Run `systemctl restart postgresql@19-main` and reconnect. Verify the **running server** with `SELECT version(), pg_is_in_recovery();` on B and check `SHOW archive_mode;`. Expect true for recovery and on for archiving.
2. On A, confirm B has returned to streaming. Insert a unique pre-change tag in orders.ha_marker, capture the flushed LSN after commit, and verify B has replayed it and can read the row. Stop here on replication or extension errors; A still serves clients.
3. On **B as postgres**, run `repmgr -f /etc/repmgr.conf standby switchover --dry-run`, then `repmgr -f /etc/repmgr.conf standby switchover` after a clean check. Reconnect from pg-edge on port 6432. Insert a new marker and record the time and backend address. Verify that B is primary, A is streaming, and `pgbackrest --stanza=orders check` succeeds **on B**. This forces an archival check from the new timeline before you touch A.
4. On **A root**, repeat the same package review, update and restart as for B. Check its running version, recovery state and WAL receiver. Compare package versions on both machines. Confirm A replays the edge client's marker.
5. On **B primary**, query the extension versions below. Review extension-specific release notes. Apply a required SQL extension update only in the databases containing that extension, after both nodes have its binaries. The primary's catalog changes replicate physically. Never run ALTER EXTENSION on the standby.

```sql
SELECT e.extname, e.extversion AS installed, a.default_version AS packaged
FROM pg_extension e JOIN pg_available_extensions a ON a.name=e.extname
ORDER BY e.extname;
SELECT count(*), sum(amount) FROM orders.purchase;
SELECT calls FROM pg_stat_statements LIMIT 1;
```

If returning to the original topology, perform the lesson 10 **planned switchover** on A, verify a fresh pooled write, and run the pgBackRest check on A again. Take and inspect a new full backup on the final primary.

## Make the release decision

**Accept** when both running versions and packages match the intended build, the application connects through the original endpoint, the orders row count and amount sum match lesson 3, replay advances, the active writer archives WAL and the backup status is ok. Report the two running versions, the timeline, service interruption, archive check and marker tags.

**If validation fails**, keep the healthy writer serving, isolate the failed node and preserve logs. Avoid downgrading an active data directory or restoring one VM snapshot into the live HA pair. If the change cannot be kept, use the verified backup and required WAL on isolated, compatible binaries, reconcile writes accepted since the recovery target and plan a controlled handoff. A major upgrade additionally requires compatibility checks such as pg_upgrade --check and a separate rehearsal. [PostgreSQL versioning](https://www.postgresql.org/support/versioning/) · [Release notes](https://www.postgresql.org/docs/19/release.html) · [pgBackRest dedicated repository host](https://pgbackrest.org/user-guide.html#repo-host)
