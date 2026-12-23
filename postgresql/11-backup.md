# 11 · Build a recoverable backup chain

**Task.** Prepare two answers to a request for recovery: export one application schema, and capture the physical cluster plus archived WAL. pg_dump resembles Data Pump in scope. pgBackRest full/differential backups and WAL archiving address a recovery problem closer to RMAN plus archived redo. A streaming standby reproduces an accidental DELETE, so it cannot substitute for either recovery path.

## Export and inventory

On **A as postgres**:

```bash
umask 077
install -d -m 700 ~/lab-backup
pg_dump -Fc -d lab -n orders -f ~/lab-backup/orders.dump
pg_restore --list ~/lab-backup/orders.dump | head -40
pg_dumpall --globals-only --no-role-passwords > ~/lab-backup/globals.sql
```

The archive contains the selected schema and its data at a consistent snapshot. Inspect globals.sql for roles needed by the grants. Passwords were deliberately omitted. The physical backup includes all databases and role catalogs. Another built-in option, pg_basebackup, makes a physical base copy (also used in standby provisioning). It needs an appropriate WAL chain for recovery beyond that copy.

## Configure a pgBackRest repository

On both database nodes record the working archive settings before changing roles in later drills. On **A as root** verify available space with `df -h /var/lib/postgresql /var/lib`. Install `apt-get install -y pgbackrest`. On this dedicated VM create the following settings. Lesson 12 transfers the repository to pg-edge to prove the restore off the database server.

```bash
install -d -m 750 -o postgres -g postgres /var/lib/pgbackrest
install -d -m 755 /etc/pgbackrest
cat > /etc/pgbackrest/pgbackrest.conf <<'CONF'
[global]
repo1-path=/var/lib/pgbackrest
repo1-retention-full=2
start-fast=y
[orders]
pg1-path=/var/lib/postgresql/19/main
CONF
cat > /etc/postgresql/19/main/conf.d/40-archive.conf <<'CONF'
archive_mode = on
archive_command = 'pgbackrest --stanza=orders archive-push %p'
CONF
systemctl restart postgresql@19-main
```

On **A as postgres** create the stanza promptly, then check WAL archival and take a full backup:

```bash
pgbackrest --stanza=orders stanza-create
pgbackrest --stanza=orders check
pgbackrest --stanza=orders --type=full backup
pgbackrest --stanza=orders info
```

Record the full backup label and its WAL start/stop segments. Verify the standby returns to streaming after the restart. This lab's initial repository shares A's VM and failure domain. A production archive should survive loss of the database host and follow the writer after a role change. Each candidate writer needs working archive configuration and access to the same protected repository. In this course, keep A primary until the copy for lesson 12 is complete.

## Establish a known recovery target

On **A in lab** create a small ledger and commit the first row (psql autocommit on).

```sql
CREATE TABLE orders.recovery_drill (id integer PRIMARY KEY, detail text);
INSERT INTO orders.recovery_drill VALUES (1,'keep this transaction');
```

On **A as postgres** run `pgbackrest --stanza=orders --type=diff backup` and `pgbackrest --stanza=orders info`. Record the differential backup label. Wait for the backup to finish before executing the following in psql. Choose a new unique restore point name if you repeat the exercise and use that name in lesson 12.

```sql
SELECT pg_create_restore_point('orders_before_delete');
BEGIN;
DELETE FROM orders.recovery_drill WHERE id=1;
INSERT INTO orders.recovery_drill VALUES (2,'committed after target');
COMMIT;
SELECT pg_walfile_name(pg_current_wal_insert_lsn()) AS segment_to_archive;
SELECT pg_switch_wal();
SELECT archived_count, last_archived_wal, last_archived_time, failed_count
FROM pg_stat_archiver;
TABLE orders.recovery_drill;
```

Record segment_to_archive. As **A postgres**, run `pgbackrest --stanza=orders check`. Prove the recorded segment is retrievable: set `SEG` to the actual 24-character segment name, run `pgbackrest --stanza=orders archive-get "$SEG" "$HOME/lab-backup/$SEG"`, and check the file exists. If it is unavailable, inspect pg_stat_archiver, the server log and free space. A failed archive command causes WAL accumulation. Protect the backup and archived WAL together.

**Pass when** info reports full and differential backups with status ok, the archive-get succeeds and the live table contains only row 2. A backup label alone does not establish recoverability. The next lesson tests both methods. [pg_dump](https://www.postgresql.org/docs/19/app-pgdump.html) · [pgBackRest user guide](https://pgbackrest.org/user-guide.html)
