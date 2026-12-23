# 09 · Put a pool and a role-aware proxy in front of the writer

**Task.** Give an application a stable connection string and limit its database sessions. PgBouncer pools connections much like an application pool or DRCP. HAProxy chooses the current writer. repmgr controls promotion. A listening PostgreSQL port answers on a standby too, so the proxy must check the database role.

```text
psql on pg-edge → PgBouncer 127.0.0.1:6432 → HAProxy 127.0.0.1:5000 → primary:5432
                                                  └─ checks both database roles via SQL
```

## Prepare the edge VM and probe

Build pg-edge with the [Incus recipe](../incus/postgresql.md) at the reserved EDGE address. In the **Incus host shell** from lesson 8, run:

```bash
incus exec pg-edge -- bash -c 'printf "A=%s\nB=%s\nEDGE=%s\n" "$1" "$2" "$3" > /etc/lab-nodes.env' _ "$A" "$B" "$EDGE"
```

On **pg-edge as root**, run `systemctl stop postgresql@19-main` (this VM only needs the client), then `apt-get update && apt-get install -y haproxy pgbouncer postgresql-client-19`. The two proxy listeners will bind to loopback. Take copies of their packaged configuration files before replacing them.

On the **primary in psql**, run `CREATE ROLE ha_probe LOGIN CONNECTION LIMIT 4;` and `\password ha_probe`. Choose a generated password without colons or backslashes for the passfile. The role uses the postgres database's default CONNECT privilege and can call pg_is_in_recovery(). It needs no table grants. Check it can log into **both nodes** from pg-edge using `psql "host=$A dbname=postgres user=ha_probe sslmode=require" -W` and then `$B` (source /etc/lab-nodes.env first).

## Configure HAProxy

As **pg-edge root**, install a probe with bounded connection and query times and a passfile readable by the HAProxy service identity. Its exit status controls which server is marked up.

```bash
source /etc/lab-nodes.env
install -m 600 -o haproxy -g haproxy /dev/null /etc/haproxy/probe.pgpass
read -rsp 'ha_probe password: ' pw; echo
printf '*:5432:postgres:ha_probe:%s\n' "$pw" > /etc/haproxy/probe.pgpass
unset pw
cat > /usr/local/bin/pg-writer-check <<'SH'
#!/bin/sh
export PGPASSFILE=/etc/haproxy/probe.pgpass PGCONNECT_TIMEOUT=2 PGSSLMODE=require
export PGOPTIONS='-c statement_timeout=1500'
role=$(/usr/lib/postgresql/19/bin/psql -XAtw -h "$3" -p "$4" -U ha_probe -d postgres \
  -c 'SELECT NOT pg_is_in_recovery()') || exit 1
[ "$role" = t ]
SH
chmod 755 /usr/local/bin/pg-writer-check
runuser -u haproxy -- /usr/local/bin/pg-writer-check unused unused "$A" 5432
echo "$?"
runuser -u haproxy -- /usr/local/bin/pg-writer-check unused unused "$B" 5432
echo "$?"
```

Expect 0 on A and 1 on B while B is healthy and in recovery. A login error also yields a failed check, so inspect its message. The dedicated lab proxy allows an external check program and runs it as haproxy. This sample configuration uses the guest filesystem so psql and its libraries are visible.

```bash
cp -pn /etc/haproxy/haproxy.cfg /etc/haproxy/haproxy.cfg.packaged
cat > /etc/haproxy/haproxy.cfg <<CONF
global
    user haproxy
    group haproxy
    external-check
    insecure-fork-wanted
defaults
    mode tcp
    timeout connect 3s
    timeout client 60s
    timeout server 60s
    timeout check 4s
frontend local_writer
    bind 127.0.0.1:5000
    default_backend pg_writer
backend pg_writer
    option external-check
    external-check path /usr/bin:/bin
    external-check command /usr/local/bin/pg-writer-check
    default-server inter 3s fall 2 rise 2 on-marked-down shutdown-sessions
    server pg-a $A:5432 check
    server pg-b $B:5432 check
CONF
haproxy -c -f /etc/haproxy/haproxy.cfg && systemctl restart haproxy
```

## Configure PgBouncer

Transfer the existing SCRAM verifier directly between guests. Run on the **Incus host**. This fresh lab uses the Ubuntu package's postgres service account for PgBouncer. Check with `incus exec pg-edge -- systemctl cat pgbouncer` and adapt the file owner if the service specifies another identity. The verifier is sensitive.

```bash
set -o pipefail
incus exec pg-a -- runuser -u postgres -- psql -XAt -d postgres \
  -c "SELECT format('\"orders_app\" \"%s\"', rolpassword) FROM pg_authid WHERE rolname='orders_app' AND rolpassword LIKE 'SCRAM-SHA-256%'" |
  incus exec pg-edge -- bash -c 'umask 077; cat > /etc/pgbouncer/lab-users.txt && test -s /etc/pgbouncer/lab-users.txt && chown postgres:postgres /etc/pgbouncer/lab-users.txt'
```

On **pg-edge as root** configure the pool. Leave the backend user unspecified. With SCRAM on both sides, the same user and exact same verifier allow PgBouncer to authenticate to PostgreSQL. Repeat the transfer after rotating the application's password.

```bash
cp -pn /etc/pgbouncer/pgbouncer.ini /etc/pgbouncer/pgbouncer.ini.packaged
cat > /etc/pgbouncer/pgbouncer.ini <<'CONF'
[databases]
lab = host=127.0.0.1 port=5000 dbname=lab
[pgbouncer]
listen_addr = 127.0.0.1
listen_port = 6432
unix_socket_dir = /var/run/postgresql
pidfile = /var/run/postgresql/pgbouncer.pid
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/lab-users.txt
pool_mode = transaction
default_pool_size = 3
max_client_conn = 30
server_tls_sslmode = require
stats_users = orders_app
CONF
systemctl restart pgbouncer
systemctl is-active haproxy pgbouncer
ss -ltn | grep -E ':(5000|6432) '
```

## Observe pooling and routing

From **pg-edge** log in with the orders_app password:

```bash
psql -X -h 127.0.0.1 -p 6432 -U orders_app -d lab -W
```

Run `SELECT inet_server_addr(), pg_is_in_recovery(), pg_backend_pid();` and a transaction that updates the status of order 42 then commits. Expect A's address, false and UPDATE 1. In three separate pooled sessions run `BEGIN;` followed by `SELECT pg_backend_pid();` and keep them open. A fourth session's query should wait. In another terminal connect to database `pgbouncer` on port 6432 as orders_app and run `SHOW POOLS;`. Expect at most three active backend connections for lab/orders_app and a waiting client. Perform this test within the proxy’s 60-second idle timeout, or increase both proxy timeouts and reload HAProxy before the exercise. Commit the first three transactions and observe the fourth finish. Close the clients.

**Pass when** you can show both the writer's address and the pool limit. Transaction pooling can assign different backends to consecutive transactions. Keep session-affine features such as LISTEN or persistent temporary tables on a suitable session pool. This single edge VM is itself a failure point. [PgBouncer configuration](https://www.pgbouncer.org/config.html) · [HAProxy configuration](https://docs.haproxy.org/)
