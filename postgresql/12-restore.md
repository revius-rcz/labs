# 12 · Recover one schema and perform off-host PITR

**Task.** A user committed a DELETE. Recover the missing row on a separate instance and supply evidence of which later transaction was excluded. Oracle DBAs can think of an auxiliary RMAN restore with an UNTIL target. Here the target is a named WAL restore point after a particular backup.

## Restore the schema export

On **A as postgres** create a fresh database. Use a new target name on a repeat run. The roles referenced in the archive already exist in this cluster.

```bash
createdb -T template0 orders_logical_check
pg_restore --exit-on-error --single-transaction -d orders_logical_check ~/lab-backup/orders.dump
psql -d orders_logical_check -c 'SELECT count(*),sum(amount) FROM orders.purchase'
psql -d orders_logical_check -c '\dp orders.purchase'
```

Expect 100,000 rows and 10,050,000.00. Inspect table ownership with `\dt+ orders.*`. The later recovery_drill table was created after this export. The logical restore created neither a new physical instance nor a WAL recovery target.

## Copy the backup to the recovery VM

Use pg-edge's installed PostgreSQL 19 binaries. Keep its original 19/main service stopped and its pool/proxy running. On **pg-edge as root**, install `apt-get install -y pgbackrest` and compare `pgbackrest version` and `/usr/lib/postgresql/19/bin/postgres --version` with A. Use matching versions for this drill. Confirm space for the repository and the restored instance.

On **A** finish lesson 11's archive-get first. Pause backup/retention jobs during transfer. With no backup/expiry in progress, all backup sets and WAL through the target are complete. On the **host** run this once into a fresh path. If repeating, use a new empty directory and adapt repo1-path below.

```bash
set -o pipefail
incus exec pg-edge -- install -d -m 750 -o postgres -g postgres /var/lib/pgbackrest-drill
incus exec pg-a -- runuser -u postgres -- tar -C /var/lib/pgbackrest -cf - . |
  incus exec pg-edge -- runuser -u postgres -- tar -C /var/lib/pgbackrest-drill -xf -
```

On **pg-edge as root** prepare the configuration for this restore only. The new server has a private socket directory and no TCP listener. The original source and standby continue serving.

```bash
install -d -m 755 /etc/pgbackrest
cat > /etc/pgbackrest/pgbackrest.conf <<'CONF'
[global]
repo1-path=/var/lib/pgbackrest-drill
[orders]
pg1-path=/var/lib/postgresql/orders-pitr
CONF
install -d -m 700 -o postgres -g postgres /var/lib/postgresql/orders-pitr /var/lib/postgresql/pitr-socket
```

## Restore through the named point

On **pg-edge as postgres**, run `pgbackrest --stanza=orders info`. Set LABEL to the exact **differential backup label from lesson 11**. Its stop point precedes the named restore point. Start with an empty target directory. Record the start time for your RTO measurement.

```bash
read -rp 'Differential backup label: ' LABEL
date -Ins
pgbackrest --stanza=orders --set="$LABEL" --type=name \
  --target=orders_before_delete --target-action=promote restore
```

The packaged source keeps its server configuration below /etc, outside PGDATA. Supply a minimal recovery configuration and a socket-only HBA file. pgBackRest has placed the restore command and target in the restored postgresql.auto.conf. Leave them in place. The command-line overrides below isolate this instance even if the backup contains old service settings.

```bash
D=/var/lib/postgresql/orders-pitr
S=/var/lib/postgresql/pitr-socket
BIN=/usr/lib/postgresql/19/bin
cat > "$D/postgresql.conf" <<'CONF'
shared_preload_libraries = 'pg_stat_statements'
CONF
printf 'local all postgres peer\n' > "$D/pg_hba.conf"
touch "$D/pg_ident.conf"
chmod 600 "$D/postgresql.conf" "$D/pg_hba.conf" "$D/pg_ident.conf"
"$BIN/pg_ctl" -D "$D" -l "$HOME/orders-pitr.log" -w -t 120 \
  -o "-c listen_addresses='' -p 55432 -c unix_socket_directories=$S -c archive_mode=off -c external_pid_file='' -c hba_file=$D/pg_hba.conf" start
```

If startup or recovery fails, inspect `tail -80 ~/orders-pitr.log`. A missing segment or “recovery ended before configured recovery target was reached” means the archive/target combination is incomplete. Check the label, target name and archive-get before attempting another restore to an empty directory. If the recovery log reports a lower parameter limit than the source, match that parameter in the recovery configuration (for example max_connections or max_worker_processes), then retry startup.

```bash
psql -X -h "$S" -p 55432 -d lab -c 'SHOW data_directory' \
  -c 'SELECT pg_is_in_recovery()' -c 'TABLE orders.recovery_drill'
date -Ins
```

Hot standby can accept read-only connections before replay reaches the target. Repeat the query until recovery is false; check the log for the named point and promotion. Expect only row 1. Connect separately to **A port 5432**, where only row 2 exists. Record the elapsed restore time, restored data directory, row IDs and timeline from `SELECT timeline_id FROM pg_control_checkpoint();` on the recovered server after `CHECKPOINT;`.

As **pg-edge postgres**, stop just the restored instance with `"$BIN/pg_ctl" -D "$D" -m fast -w stop`. Retain its log and the copied repository for lesson 15.

**Pass when** you can show two simultaneous, different row sets at the two connection endpoints and a successful logical restore. State how you would recover just the lost row into a live application: export it, validate business keys and later changes, then apply an explicitly reviewed transaction. [Recovery target settings](https://www.postgresql.org/docs/19/runtime-config-wal.html#RUNTIME-CONFIG-WAL-RECOVERY-TARGET) · [pgBackRest restore options](https://pgbackrest.org/command.html#command-restore)
