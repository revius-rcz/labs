# PostgreSQL 19 replication with repmgr, PgBouncer and HAProxy

Build three Ubuntu 26.04 LTS VMs. Clients always connect to **`pg-gw:6432`** (use the gateway IP unless you have DNS for that name). PgBouncer pools transactions. Its backend is HAProxy on the same VM. HAProxy checks which PostgreSQL server is writable. repmgr sets up physical streaming replication and promotes the standby when you tell it to.

| VM | Example static IP | Initial role |
| --- | --- | --- |
| `pg-db1` | `10.21.118.101` | PostgreSQL primary, repmgr node 1 |
| `pg-db2` | `10.21.118.102` | PostgreSQL hot standby, repmgr node 2 |
| `pg-gw` | `10.21.118.103` | PgBouncer on `:6432` → HAProxy on `127.0.0.1:5000` → primary on `:5432` |

This is a private, single-host lab with asynchronous replication and operator-controlled promotion. A sudden primary loss can lose commits that have not reached the standby. The gateway and Incus host are each a single point of failure. The lab uses SCRAM authentication on a trusted bridge; configure TLS before carrying application traffic across an untrusted network.

## 1. Launch the three VMs

Start with the [prepared Incus host](host_config.md). Use one Bash session **on the host** for every block below. Run the sections in order and stop on any error. Use three fresh instance names and free addresses in your bridge subnet. An existing standalone database is outside this setup.

From the repository’s `incus/` directory (or `/opt/incus` with [postgres-vm.yaml](postgres-vm.yaml) saved there):

```bash
DB1=pg-db1; IP1=10.21.118.101
DB2=pg-db2; IP2=10.21.118.102
GW=pg-gw;   GW_IP=10.21.118.103
BRIDGE_CIDR=$(incus network get incusbr0 ipv4.address)
GATEWAY=${BRIDGE_CIDR%/*}
PREFIX=${BRIDGE_CIDR#*/}
incus network list-leases incusbr0
incus network list-allocations
sudo apt install postgresql-client openssl
```

Use the working PostgreSQL provisioning file for both database VMs. On VM 3 install the gateway packages and a SQL client. The Bash function wraps the same direct Incus launch command used in the [single-VM guide](postgresql.md).

```bash
launch_lab_vm() {
  incus launch images:ubuntu/26.04/cloud "$1" --vm \
    -d "eth0,ipv4.address=$2" \
    -c "cloud-init.network-config=version: 2
ethernets:
  enp5s0:
    dhcp4: false
    addresses: [$2/$PREFIX]
    routes: [{to: default, via: $GATEWAY}]
    nameservers: {addresses: [$GATEWAY]}"
}

launch_lab_vm "$DB1" "$IP1" < postgres-vm.yaml
launch_lab_vm "$DB2" "$IP2" < postgres-vm.yaml
launch_lab_vm "$GW" "$GW_IP" <<'YAML'
config:
  limits.cpu: "2"
  limits.memory: 2GiB
  cloud-init.user-data: |
    #cloud-config
    package_update: true
    packages: [haproxy, pgbouncer, postgresql-client]
YAML
```

Once the guest agents respond, check all three results. Retry the status check if the agent is unavailable during the first boot. Each result must be `done` with exit code zero.

```bash
for vm in "$DB1" "$DB2" "$GW"; do
  incus exec "$vm" -- cloud-init status --wait || break
done
incus list
```

Install the matching repmgr binaries and extension on both database nodes. The existing PostgreSQL recipe already enabled the PostgreSQL APT repository. Both nodes should report the same PostgreSQL 19.x and repmgr versions. [PGDG repmgr packages](https://apt.postgresql.org/pub/repos/apt/pool/main/r/repmgr/)

```bash
for vm in "$DB1" "$DB2"; do
  incus exec "$vm" -- apt-get install -y postgresql-19-repmgr || break
  incus exec "$vm" -- /usr/lib/postgresql/19/bin/repmgr --version
  incus exec "$vm" -- pg_lsclusters
done
```

**Network paths.** The host client needs TCP 6432 to VM 3. VM 3 needs TCP 5432 to each database. The database nodes need TCP 5432 to each other in both directions so their roles can reverse. On a host where UFW logs show same-bridge guest traffic being dropped, add these scoped forwarding rules. If a guest also runs a firewall, allow the corresponding sources on its listening port.

```bash
for db_ip in "$IP1" "$IP2"; do
  sudo ufw route allow in on incusbr0 out on incusbr0 from "$GW_IP" to "$db_ip" port 5432 proto tcp
done
sudo ufw route allow in on incusbr0 out on incusbr0 from "$IP1" to "$IP2" port 5432 proto tcp
sudo ufw route allow in on incusbr0 out on incusbr0 from "$IP2" to "$IP1" port 5432 proto tcp
```

## 2. Configure PostgreSQL and repmgr on both nodes

These helpers run local administrative commands over the Incus agent. `dbsql` connects through PostgreSQL’s Unix socket as `postgres`. `rmgr` runs the PostgreSQL 19 build of repmgr with the node’s own configuration.

```bash
set -o pipefail
dbsql() {
  local vm=$1
  shift
  incus exec "$vm" -T --cwd /var/lib/postgresql -- runuser -u postgres -- \
    psql -X -v ON_ERROR_STOP=1 "$@"
}
rmgr() {
  local vm=$1
  shift
  incus exec "$vm" -T --cwd /var/lib/postgresql -- runuser -u postgres -- \
    /usr/lib/postgresql/19/bin/repmgr -f /etc/repmgr.conf "$@"
}
REPMGR_PASS=$(openssl rand -hex 24)
APP_PASS=$(openssl rand -hex 24)
PROBE_PASS=$(openssl rand -hex 24)
```

Generate these passwords once for this build. Save `APP_PASS` in your password manager for future client sessions. The lab uses a dedicated PostgreSQL superuser for repmgr administration. The application and routing probe each use their own unprivileged login.

The Ubuntu packages keep server configuration under `/etc/postgresql/19/main`, outside the data directory. Configure both machines individually so a base backup cannot overwrite the destination’s listener address or node ID. The `.pgpass` file belongs to the guest’s `postgres` OS account. [repmgr configuration](https://www.repmgr.org/docs/current/configuration-file.html)

```bash
configure_node() (
  set -eu
  vm=$1; node_id=$2; node_ip=$3
  incus exec "$vm" -T -- tee /etc/postgresql/19/main/conf.d/replication.conf >/dev/null <<EOF
listen_addresses = '127.0.0.1,$node_ip'
wal_level = replica
hot_standby = on
max_wal_senders = 10
max_replication_slots = 10
max_slot_wal_keep_size = '1GB'
shared_preload_libraries = 'repmgr'
EOF
  incus exec "$vm" -T -- tee -a /etc/postgresql/19/main/pg_hba.conf >/dev/null <<EOF
host  repmgr       repmgr       $IP1/32     scram-sha-256
host  repmgr       repmgr       $IP2/32     scram-sha-256
host  replication  repmgr       $IP1/32     scram-sha-256
host  replication  repmgr       $IP2/32     scram-sha-256
host  postgres     router_probe $GW_IP/32   scram-sha-256
host  lab          lab_app      $GW_IP/32   scram-sha-256
EOF
  incus exec "$vm" -T -- tee /etc/repmgr.conf >/dev/null <<EOF
node_id=$node_id
node_name='$vm'
conninfo='host=$node_ip port=5432 dbname=repmgr user=repmgr connect_timeout=3'
data_directory='/var/lib/postgresql/19/main'
pg_bindir='/usr/lib/postgresql/19/bin'
use_replication_slots=true
failover=manual
EOF
  printf '%s:5432:*:repmgr:%s\n' "$IP1" "$REPMGR_PASS" "$IP2" "$REPMGR_PASS" |
    incus exec "$vm" -T -- runuser -u postgres -- sh -c \
      'umask 077; cat > /var/lib/postgresql/.pgpass'
  incus exec "$vm" -- systemctl restart postgresql@19-main
)
configure_node "$DB1" 1 "$IP1"
configure_node "$DB2" 2 "$IP2"
```

Create the roles, repmgr metadata database, and a small application table on **VM 1 only**. The first-boot recipe already created `lab`. The standby will inherit the roles, password verifiers, grants and data by physical replication.

```bash
dbsql "$DB1" -d postgres <<SQL
SET password_encryption = 'scram-sha-256';
CREATE ROLE repmgr LOGIN SUPERUSER PASSWORD '$REPMGR_PASS';
CREATE DATABASE repmgr OWNER repmgr;
CREATE ROLE lab_app LOGIN PASSWORD '$APP_PASS';
CREATE ROLE router_probe LOGIN PASSWORD '$PROBE_PASS';
SQL
dbsql "$DB1" -d lab <<'SQL'
CREATE TABLE public.route_test (
    marker text PRIMARY KEY,
    writer inet NOT NULL DEFAULT inet_server_addr()
);
GRANT CONNECT ON DATABASE lab TO lab_app;
GRANT USAGE ON SCHEMA public TO lab_app;
GRANT SELECT, INSERT ON public.route_test TO lab_app;
SQL
rmgr "$DB1" primary register
```

## 3. Clone VM 2 and verify streaming replication

Stop VM 2’s newly installed standalone cluster and move its original data directory aside. This step is **only for the fresh lab standby**. It preserves the original directory and refuses to replace an existing saved copy. Have enough disk space for the base backup.

```bash
park_data() {
  incus exec "$1" -- sh -eu -c '
    dir=/var/lib/postgresql/19/main
    test ! -e "$dir.$1"
    mv -T "$dir" "$dir.$1"
    install -d -o postgres -g postgres -m 0700 "$dir"
  ' sh "$2"
}
clone_from() {
  local target=$1 source_ip=$2
  rmgr "$target" -h "$source_ip" -p 5432 -U repmgr -d repmgr standby clone --dry-run &&
    rmgr "$target" -h "$source_ip" -p 5432 -U repmgr -d repmgr standby clone
}

incus exec "$DB2" -- systemctl stop postgresql@19-main &&
  park_data "$DB2" fresh-install &&
  clone_from "$DB2" "$IP1" &&
  incus exec "$DB2" -- systemctl start postgresql@19-main &&
  rmgr "$DB2" standby register --wait-sync=60
```

Check **both** views. repmgr should show node 1 as primary and node 2 as its standby. VM 1 should report a streaming sender to VM 2, and VM 2 should report `t` for recovery. A slot retains WAL during short interruptions. If the standby falls beyond the configured 1 GiB retention limit, it may need a fresh clone. [repmgr standby clone](https://www.repmgr.org/docs/current/repmgr-standby-clone.html) · [PostgreSQL streaming replication](https://www.postgresql.org/docs/19/warm-standby.html)

```bash
rmgr "$DB1" cluster show
dbsql "$DB1" -d postgres -c 'SELECT client_addr, state, sync_state, replay_lsn FROM pg_stat_replication;'
dbsql "$DB2" -d postgres -c 'SELECT pg_is_in_recovery(), pg_last_wal_replay_lsn();'
```

## 4. Make HAProxy select the writable database

On VM 3, HAProxy listens on loopback TCP 5000. For each backend it runs a SQL check as `router_probe`. A node passes only if the connection succeeds, recovery is off, and the session is writable. An ordinary PostgreSQL port check would also pass on a healthy standby.

The following replaces the stock HAProxy configuration on the **fresh gateway VM**. The external check runs as the `haproxy` OS user and needs access to the guest’s `psql` client. This config enables HAProxy’s external-check facility and runs without a chroot. Its password file is readable only by `haproxy`. [HAProxy external checks](https://docs.haproxy.org/3.2/configuration.html#external-check%20command)

```bash
incus exec "$GW" -- install -o haproxy -g haproxy -m 0600 /dev/null /etc/haproxy/probe.pgpass
printf '%s:5432:postgres:router_probe:%s\n' "$IP1" "$PROBE_PASS" "$IP2" "$PROBE_PASS" |
  incus exec "$GW" -T -- tee /etc/haproxy/probe.pgpass >/dev/null

incus exec "$GW" -T -- tee /usr/local/bin/pg-writable >/dev/null <<'SH'
#!/bin/sh
set -eu
export PGPASSFILE=/etc/haproxy/probe.pgpass
result=$(/usr/bin/psql -XAtqw \
  "host=$3 port=$4 user=router_probe dbname=postgres connect_timeout=2 sslmode=disable" \
  -c "SELECT NOT pg_is_in_recovery() AND current_setting('transaction_read_only') = 'off'")
test "$result" = t
SH
incus exec "$GW" -- chmod 0755 /usr/local/bin/pg-writable

incus exec "$GW" -T -- tee /etc/haproxy/haproxy.cfg >/dev/null <<EOF
global
    user haproxy
    group haproxy
    external-check
    insecure-fork-wanted

defaults
    mode tcp
    timeout connect 3s
    timeout check 4s
    timeout client 1h
    timeout server 1h

frontend local_pg
    bind 127.0.0.1:5000
    default_backend writers

backend writers
    option external-check
    external-check path /usr/bin:/bin
    external-check command /usr/local/bin/pg-writable
    default-server inter 3s fall 2 rise 2 on-marked-down shutdown-sessions
    server db1 $IP1:5432 check init-state fully-down
    server db2 $IP2:5432 check init-state fully-down
EOF

incus exec "$GW" -- haproxy -c -f /etc/haproxy/haproxy.cfg &&
  incus exec "$GW" -- systemctl restart haproxy
```

Test the checker from VM 3 using HAProxy’s service account. The first command must succeed and the second must exit nonzero. The two unused arguments reproduce HAProxy’s external-check calling convention.

```bash
incus exec "$GW" -- runuser -u haproxy -- /usr/local/bin/pg-writable unused unused "$IP1" 5432
if incus exec "$GW" -- runuser -u haproxy -- /usr/local/bin/pg-writable unused unused "$IP2" 5432; then
  echo 'STOP: VM 2 unexpectedly accepts writes'
else
  echo 'VM 2 is excluded; confirm it is streaming in step 3'
fi
```

## 5. Put PgBouncer in front of HAProxy

PgBouncer exposes only the `lab` database and uses transaction pooling. Its sole backend is `127.0.0.1:5000`. Copy the application role’s **exact** SCRAM verifier from PostgreSQL into PgBouncer’s protected auth file. Both ends use SCRAM and the database mapping preserves the client user. [PgBouncer authentication and pooling](https://www.pgbouncer.org/config.html)

```bash
POOL_USER=$(incus exec "$GW" -- systemctl show -p User --value pgbouncer)
POOL_USER=${POOL_USER:-postgres}
incus exec "$GW" -- install -o "$POOL_USER" -m 0600 /dev/null /etc/pgbouncer/lab-users.txt
dbsql "$DB1" -At -d postgres -c \
  "SELECT format('\"%s\" \"%s\"', rolname, rolpassword) FROM pg_authid WHERE rolname='lab_app';" |
  incus exec "$GW" -T -- tee /etc/pgbouncer/lab-users.txt >/dev/null

incus exec "$GW" -T -- tee /etc/pgbouncer/pgbouncer.ini >/dev/null <<EOF
[databases]
lab = host=127.0.0.1 port=5000 dbname=lab

[pgbouncer]
listen_addr = $GW_IP
listen_port = 6432
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/lab-users.txt
pool_mode = transaction
default_pool_size = 10
max_client_conn = 100
server_login_retry = 2
query_wait_timeout = 10
server_tls_sslmode = disable
EOF
incus exec "$GW" -- systemctl restart pgbouncer
incus exec "$GW" -- systemctl is-active haproxy pgbouncer
```

## 6. Prove a pooled write reaches VM 1 and replicates to VM 2

All `pool_sql` calls below open a **new client connection from the host** to the gateway’s IP on port 6432, using the ordinary application account. Allow a few seconds for the initial health checks. The first insert must show `writer = 10.21.118.101` and `in_recovery = f` with the example addresses.

```bash
pool_sql() {
  PGPASSWORD="$APP_PASS" PGCONNECT_TIMEOUT=5 psql -X -v ON_ERROR_STOP=1 \
    -h "$GW_IP" -p 6432 -U lab_app -d lab "$@"
}
pool_sql -c "INSERT INTO public.route_test(marker) VALUES ('before-promotion')
             RETURNING marker, writer, pg_is_in_recovery() AS in_recovery;"
dbsql "$DB2" -d lab -c 'TABLE public.route_test;'
```

Replication is asynchronous. Repeat the direct read on VM 2 until it shows `before-promotion` with VM 1’s IP. If it stays empty, inspect `pg_stat_replication` on VM 1 and `pg_stat_wal_receiver` on VM 2 before continuing.

## 7. Fence VM 1 and promote VM 2 with repmgr

This exercise uses **manual failover with a planned write pause**. Leave HAProxy and PgBouncer running. Stop all application writes, including direct database clients, and keep them paused through promotion. The block below records a flushed WAL position on VM 1 and waits up to 60 seconds for VM 2 to replay it. It then stops and masks the old PostgreSQL service, powers off VM 1, confirms its Incus state, and runs repmgr promotion on VM 2. Masking prevents an accidental VM restart from bringing up the old writable database.

```bash
(
  set -eu
  target=$(dbsql "$DB1" -At -d postgres -c 'SELECT pg_current_wal_flush_lsn()')
  caught_up=f
  for attempt in {1..30}; do
    caught_up=$(dbsql "$DB2" -At -d postgres -c \
      "SELECT pg_is_in_recovery() AND pg_last_wal_replay_lsn() >= '$target'::pg_lsn")
    [ "$caught_up" = t ] && break
    sleep 2
  done
  [ "$caught_up" = t ] || { echo 'Standby did not catch up; stopping here.' >&2; exit 1; }

  incus exec "$DB1" -- systemctl mask --now postgresql@19-main.service
  incus stop "$DB1"
  incus list "$DB1" -c ns -f csv | grep -Fx "$DB1,STOPPED"
  rmgr "$DB2" standby promote --dry-run
  rmgr "$DB2" standby promote
)
```

For an **unexpected outage**, the WAL comparison may be impossible. Establish that VM 1 is powered off or otherwise fenced before promoting VM 2. Loss of connectivity from the gateway alone does not establish that the old primary has stopped accepting writes. Keep the old node fenced until it is rebuilt as a standby. [repmgr standby promotion](https://www.repmgr.org/docs/current/repmgr-standby-promote.html)

### Verify the same gateway now writes to VM 2

First confirm PostgreSQL and repmgr see VM 2 as primary. `pg_is_in_recovery()` must return `f`. While VM 1 is off, `cluster show` can report it unreachable and return a nonzero status.

```bash
dbsql "$DB2" -d postgres -c 'SELECT pg_is_in_recovery();'
rmgr "$DB2" cluster show
```

Use the **same host, port, user and database** from step 6. The read-only probe below waits for HAProxy’s health checks and PgBouncer’s connections to settle. It submits the test write only after a new pooled connection reports VM 2’s IP and writable state.

```bash
(
  set -eu
  routed=f
  for attempt in {1..15}; do
    if [ "$(pool_sql -At -c \
      "SELECT host(inet_server_addr()) || ' ' || pg_is_in_recovery()::text")" = "$IP2 false" ]; then
      routed=t
      break
    fi
    sleep 2
  done
  [ "$routed" = t ] || { echo 'Gateway has not reached VM 2.' >&2; exit 1; }
  pool_sql -c "INSERT INTO public.route_test(marker) VALUES ('after-promotion')
               RETURNING marker, writer, pg_is_in_recovery() AS in_recovery;"
  pool_sql -c 'SELECT marker, writer FROM public.route_test ORDER BY marker;'
)
```

With the example IPs, `before-promotion` records `10.21.118.101` and `after-promotion` records `10.21.118.102`. The successful insert proves that the client passed through both PgBouncer and HAProxy to the new primary. Existing sessions or in-flight transactions can fail during the change. Reconnect and verify the outcome of an interrupted write before retrying it.

## 8. Restore redundancy by rebuilding VM 1 as a standby

VM 2 is now the source of truth. Start VM 1 with its PostgreSQL service **still masked**. Preserve its former data directory and clone from VM 2. The guard checks the mask, and the service is unmasked only after the clone has created `standby.signal`. Register node 1 with its existing ID and updated upstream.

```bash
incus start "$DB1"
```

Once the agent responds, run:

```bash
(
  set -eu
  mask=$(incus exec "$DB1" -- systemctl is-enabled postgresql@19-main.service || true)
  [ "$mask" = masked ] || { echo 'Old primary must remain masked.' >&2; exit 1; }
  park_data "$DB1" former-primary
  clone_from "$DB1" "$IP2"
  incus exec "$DB1" -- test -f /var/lib/postgresql/19/main/standby.signal
  incus exec "$DB1" -- systemctl unmask postgresql@19-main.service
  incus exec "$DB1" -- systemctl start postgresql@19-main.service
  rmgr "$DB1" standby register --upstream-node-id=2 --force --wait-sync=60
)
rmgr "$DB2" cluster show
dbsql "$DB2" -d postgres -c 'SELECT client_addr, state FROM pg_stat_replication;'
dbsql "$DB1" -d lab -c 'SELECT pg_is_in_recovery(); TABLE public.route_test;'
```

The final state should show VM 2 as primary, VM 1 as its streaming standby, and both test rows readable on VM 1. Clients continue to use VM 3 on port 6432.

### If a check fails

| Symptom | First check |
| --- | --- |
| A DB package or clone fails | Check cloud-init status, `.pgpass` ownership/mode, node-to-node TCP 5432, and the exact message from `standby clone --dry-run`. |
| HAProxy sees no writable server | Run the step 4 SQL checker against each IP as `haproxy`. Inspect `journalctl -u haproxy -b` on VM 3 and `pg_hba.conf` on the database VM. |
| PgBouncer rejects the client | Inspect `journalctl -u pgbouncer -b` on VM 3. If the application password changed, refresh the exact verifier in its auth file and reload PgBouncer. |
| A promotion or rejoin fails | Keep the former primary fenced. Inspect `repmgr cluster show` and `journalctl -u postgresql@19-main -b` on the relevant DB node before retrying. |
