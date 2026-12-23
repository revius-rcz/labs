# 10 · Switch over, fence a failed primary and recover service

**Task.** Move the writer from A to B for maintenance, then simulate losing B. Measure downtime through the pooled client endpoint. Compare Oracle Data Guard switchover and failover: a planned handoff can wait for replay, while an asynchronous failover can lose acknowledged transactions.

## Enable repmgr's remote control

A planned switchover needs passwordless SSH from the promotion candidate to the current primary as the postgres OS account. Prepare both directions for later switchovers. On **each DB VM as postgres** generate a lab-only key if this dedicated VM has no existing default Ed25519 key. Preserve any existing key.

```bash
install -d -m 700 ~/.ssh
test -f ~/.ssh/id_ed25519 || ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/id_ed25519
```

On the **Incus host** copy only public keys into the other VM. Obtain each server's public SSH host key through the Incus management channel so subsequent SSH checks can verify it. Use the same A and B address variables as in lesson 8.

```bash
for pair in 'pg-a pg-b' 'pg-b pg-a'; do
  read -r src dst <<< "$pair"
  incus exec "$src" -- cat /var/lib/postgresql/.ssh/id_ed25519.pub |
    incus exec "$dst" -- runuser -u postgres -- sh -c 'umask 077; cat >> ~/.ssh/authorized_keys'
  addr=$A
  if [ "$src" = pg-b ]; then addr=$B; fi
  incus exec "$src" -- cat /etc/ssh/ssh_host_ed25519_key.pub |
    awk -v ip="$addr" '{print ip, $1, $2}' |
    incus exec "$dst" -- runuser -u postgres -- sh -c 'umask 077; cat >> ~/.ssh/known_hosts'
done
```

From **B as postgres**, source `/etc/lab-nodes.env` and run `ssh -o BatchMode=yes "$A" hostname`. On A repeat against B. Check `sudo -n -l` on both and `repmgr -f /etc/repmgr.conf cluster show`. Resolve failures before the role change.

## Planned handoff: A → B

On **A in lab**, enable the application to write a unique marker. Grant as the owner of the table (postgres in lesson 8).

```sql
GRANT SELECT, INSERT ON orders.ha_marker TO orders_app;
```

On **pg-edge** open a pooled psql session as orders_app (lesson 9). Insert the first marker with autocommit on and confirm it is visible on B. In another edge terminal run `date -Ins` when you start the handoff. Disconnect any test clients holding transactions.

```sql
INSERT INTO orders.ha_marker(tag) VALUES ('before-switch');
SELECT inet_server_addr(), pg_is_in_recovery();
```

On **B as postgres** run the dry run and review each check. Then run the operation and inspect topology.

```bash
repmgr -f /etc/repmgr.conf standby switchover --dry-run
repmgr -f /etc/repmgr.conf standby switchover
repmgr -f /etc/repmgr.conf cluster show
```

Expect B primary and A streaming as its standby. Reconnect from pg-edge using the **same port 6432**. Run the following in a fresh session. Record the time at the first successful commit. A disconnect during the change is expected. If a commit result is ambiguous, look up its unique tag before retrying.

```sql
INSERT INTO orders.ha_marker(tag) VALUES ('on-b') RETURNING tag;
SELECT inet_server_addr(), pg_is_in_recovery(), clock_timestamp();
```

## Failover: lose B and promote A

First verify 'on-b' is visible on A. This gives a known replayed marker for comparison. On **B as root**, mask the database unit **without --now**. This leaves the running primary active but prevents it starting on the next boot. Verify both conditions; fencing matters because repmgr and a health check cannot exclude a second writer by themselves.

```bash
systemctl mask postgresql@19-main
systemctl is-enabled postgresql@19-main
systemctl is-active postgresql@19-main
```

Expect masked and active. From the pooled client commit `INSERT INTO orders.ha_marker(tag) VALUES ('last-ack-b');`. Record the acknowledgment time. On the **Incus host**, simulate power loss on the disposable pg-b:

```bash
date -Ins
incus stop pg-b --force
incus list pg-b
```

Continue only after Incus reports **STOPPED** and the old primary is held offline. Failed SQL connections alone are insufficient evidence of fencing. On **A as postgres**, record the last received and replayed LSN. If there is a gap and replay is progressing, wait for the local receiver's final WAL to replay. Resolve paused replay before promotion.

```bash
psql -d lab -c 'SELECT pg_is_in_recovery(), pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn(), pg_is_wal_replay_paused()'
repmgr -f /etc/repmgr.conf standby promote --dry-run
repmgr -f /etc/repmgr.conf standby promote
```

From the edge reconnect and insert 'after-failover' into orders.ha_marker. Record the first successful write time, `inet_server_addr()`, and `SELECT tag FROM orders.ha_marker ORDER BY created_at;`. Measured service outage includes detection, operator action, promotion and client reconnection. Report whether 'last-ack-b' survived. One result with no observed loss does not guarantee a zero RPO for asynchronous replication.

## Rebuild B from the new primary

On the **host**, start pg-b. Its database unit must still be masked. As **B root**, verify it is inactive, `pg_lsclusters` shows it down and port 5432 is closed. Keep it masked if any check is unexpected. Move the old data directory aside once, retaining it for investigation and reconciliation of any lost writes:

```bash
systemctl is-enabled postgresql@19-main
systemctl is-active postgresql@19-main
ss -ltn | grep ':5432 ' || true
test ! -e /var/lib/postgresql/19/main.former-primary && \
  mv /var/lib/postgresql/19/main /var/lib/postgresql/19/main.former-primary
```

With the old directory out of service, on **B as postgres** repeat the lesson 8 clone dry run and clone from A. Verify `test -f /var/lib/postgresql/19/main/standby.signal` before **B root** runs `systemctl unmask postgresql@19-main && systemctl start postgresql@19-main`. On **B as postgres**, run `repmgr -f /etc/repmgr.conf standby register --force` to update the existing node record. A full clone gives an unambiguous rebuild path after divergence. For large clusters investigate repmgr node rejoin with pg_rewind, its WAL prerequisites and checksums or wal_log_hints.

**Pass when** A is the sole writer, B is streaming, the edge reports A and 'after-failover' is readable on B. Record two outage durations and the surviving marker set. Keep A primary and B standby for lessons 11–15. [Switchover](https://www.repmgr.org/docs/current/repmgr-standby-switchover.html) · [repmgr standby promote](https://www.repmgr.org/docs/current/repmgr-standby-promote.html)
