# 08 · Build a physical standby with repmgr

**Task.** Turn pg-b into a readable physical copy of pg-a. Map Oracle Data Guard redo transport/apply to PostgreSQL WAL sender, receiver and replay. A Log Sequence Number (LSN) is a byte position in WAL. Replication here is asynchronous. Promotion is an operator decision. Keep repmgrd stopped throughout the course.

## Prepare the machines

Build a **fresh, disposable pg-b** with the [same Incus recipe](../incus/postgresql.md). Reserve a third address for pg-edge. On the **Incus host**, set these three variables to the real, distinct addresses. Keep this shell for lesson 9. This example uses the subnet illustrated in the provisioning guide.

```bash
A=10.50.0.20
B=10.50.0.21
EDGE=10.50.0.22
for vm in pg-a pg-b; do
  incus exec "$vm" -- bash -c 'printf "A=%s\nB=%s\nEDGE=%s\n" "$1" "$2" "$3" > /etc/lab-nodes.env' _ "$A" "$B" "$EDGE"
done
```

As **root on both database nodes** install matching packages. Check that the version of postgresql-19, including its minor release, matches on both. Align packages before cloning if needed.

```bash
source /etc/lab-nodes.env
apt-get update
apt-get install -y postgresql-19-repmgr openssh-server sudo
systemctl enable --now ssh
dpkg-query -W postgresql-19 postgresql-19-repmgr
systemctl list-units --type=service '*repmgr*'
```

If a repmgr daemon is active, stop and disable its listed unit. In **pg-a psql**, create the lab-only administrative identity. This superuser simplifies repmgr setup. It must be confined to these VMs.

```sql
CREATE ROLE repmgr LOGIN SUPERUSER;
CREATE DATABASE repmgr OWNER repmgr;
```

Set `\password repmgr` interactively. Use a generated lab password without a colon or backslash for the passfile examples. As the **postgres OS user on each DB VM**, create the credential file in the user's home. On a fresh VM this file is new. If you have other entries, merge instead of overwriting.

```bash
umask 077
read -rsp 'repmgr database password: ' pw; echo
printf '*:5432:*:repmgr:%s\n' "$pw" > ~/.pgpass
unset pw
chmod 600 ~/.pgpass
```

## Match network and PostgreSQL settings

As **root on both nodes**, leave the default socket/peer rules in place. Append the following narrow IPv4 rules on the fresh recipe, after checking that no earlier rule matches the private addresses. repmgr needs both an ordinary SQL connection and the physical replication protocol.

```bash
source /etc/lab-nodes.env
cat >> /etc/postgresql/19/main/pg_hba.conf <<CONF
hostssl repmgr      repmgr $A/32 scram-sha-256
hostssl repmgr      repmgr $B/32 scram-sha-256
hostssl replication repmgr $A/32 scram-sha-256
hostssl replication repmgr $B/32 scram-sha-256
hostssl lab orders_app    $EDGE/32 scram-sha-256
hostssl postgres ha_probe $EDGE/32 scram-sha-256
CONF
cat > /etc/postgresql/19/main/conf.d/20-observe.conf <<'CONF'
shared_preload_libraries = 'pg_stat_statements,repmgr'
CONF
cat > /etc/postgresql/19/main/conf.d/30-replication.conf <<'CONF'
listen_addresses = '*'
wal_level = replica
max_wal_senders = 10
max_replication_slots = 10
wal_keep_size = '128MB'
hot_standby = on
wal_log_hints = on
CONF
systemctl restart postgresql@19-main
runuser -u postgres -- psql -d postgres -c 'SHOW ssl' -c 'SELECT error FROM pg_hba_file_rules WHERE error IS NOT NULL'
```

Expect SSL on and zero HBA errors. The recipe uses Ubuntu's server certificate. The private-bridge exercises encrypt network connections. Lesson 14 explains identity verification. If you customized preload settings, preserve them on both nodes. Configuration below /etc is outside PGDATA and physical replication does not synchronize it.

## Register the primary and clone the standby

As **root on each DB node**, choose its own ID, name and address. Use the first assignment on A and the second on B. Then run the common block.

```bash
# pg-a only
source /etc/lab-nodes.env; id=1; node=pg-a; addr=$A
```

```bash
# pg-b only
source /etc/lab-nodes.env; id=2; node=pg-b; addr=$B
```

```bash
cat > /etc/repmgr.conf <<CONF
node_id=$id
node_name='$node'
conninfo='host=$addr port=5432 user=repmgr dbname=repmgr sslmode=require connect_timeout=3'
data_directory='/var/lib/postgresql/19/main'
pg_bindir='/usr/lib/postgresql/19/bin'
use_replication_slots=yes
failover=manual
service_start_command='/usr/bin/sudo -n /usr/bin/systemctl start postgresql@19-main'
service_stop_command='/usr/bin/sudo -n /usr/bin/systemctl stop postgresql@19-main'
service_restart_command='/usr/bin/sudo -n /usr/bin/systemctl restart postgresql@19-main'
service_reload_command='/usr/bin/sudo -n /usr/bin/systemctl reload postgresql@19-main'
CONF
cat > /etc/sudoers.d/repmgr-lab <<'SUDO'
postgres ALL=(root) NOPASSWD: /usr/bin/systemctl start postgresql@19-main, /usr/bin/systemctl stop postgresql@19-main, /usr/bin/systemctl restart postgresql@19-main, /usr/bin/systemctl reload postgresql@19-main
SUDO
chmod 440 /etc/sudoers.d/repmgr-lab
visudo -cf /etc/sudoers.d/repmgr-lab
```

On **A, postgres shell**, run `repmgr -f /etc/repmgr.conf primary register`. On **B, root**, verify that B is still the freshly provisioned instance, then move its seed directory aside. Do this once. A successful clone will have A's system identifier.

```bash
hostname
pg_lsclusters
systemctl stop postgresql@19-main
test ! -e /var/lib/postgresql/19/main.seed && \
  mv /var/lib/postgresql/19/main /var/lib/postgresql/19/main.seed
```

On **B, postgres shell**:

```bash
source /etc/lab-nodes.env
repmgr -f /etc/repmgr.conf -h "$A" -U repmgr -d repmgr standby clone --dry-run
```

Resolve any dry-run errors first. Then:

```bash
repmgr -f /etc/repmgr.conf -h "$A" -U repmgr -d repmgr standby clone
sudo -n /usr/bin/systemctl start postgresql@19-main
repmgr -f /etc/repmgr.conf standby register
repmgr -f /etc/repmgr.conf cluster show
```

## Prove reception and replay

On A in lab create a transaction marker, then capture a WAL position **after** the commit (psql autocommit on).

```sql
CREATE TABLE orders.ha_marker (tag text PRIMARY KEY, created_at timestamptz DEFAULT clock_timestamp());
INSERT INTO orders.ha_marker(tag) VALUES ('replication-ready');
SELECT pg_current_wal_flush_lsn() AS after_commit;
SELECT application_name, state, sync_state, sent_lsn, flush_lsn, replay_lsn
FROM pg_stat_replication;
SELECT slot_name, active, restart_lsn FROM pg_replication_slots;
```

On B run `SELECT pg_is_in_recovery(), pg_last_wal_replay_lsn();` and `TABLE orders.ha_marker;`. Look for recovery=true, a visible marker and replay reaching the captured LSN on this timeline. On A expect one streaming asynchronous standby. A stalled slot can retain WAL until the disk fills. If a node fails to appear, inspect `pg_stat_wal_receiver` on B and the PostgreSQL logs on both.

**Pass when** repmgr reports both nodes, and you can identify a WAL position that B has replayed and the corresponding application row. Keep main.seed offline. [repmgr standby clone](https://www.repmgr.org/docs/current/repmgr-standby-clone.html) · [Warm standby](https://www.postgresql.org/docs/19/warm-standby.html)
