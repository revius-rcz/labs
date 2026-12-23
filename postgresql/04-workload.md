# 04 · Generate load you can reproduce

**Task.** Determine whether eight concurrent clients deliver more throughput than one on your two-vCPU VM. Keep the SQL mix, duration and dataset constant. pgbench fills a role similar to a small Swingbench driver.

In the postgres shell, create a custom pgbench transaction. It uses the orders schema directly. The client runs locally to isolate database execution from the proxy layer.

```bash
cat > ~/orders.pgbench <<'SQL'
\set oid random(1, 100000)
BEGIN;
SELECT amount FROM orders.purchase WHERE order_id = :oid;
UPDATE orders.purchase
SET status = CASE status WHEN 'new' THEN 'paid' ELSE 'new' END
WHERE order_id = :oid;
COMMIT;
SQL
set -o pipefail
pgbench -n -c 1 -j 1 -T 10 -f ~/orders.pgbench lab
for clients in 1 8; do
  PGAPPNAME=orders_bench pgbench -n -c "$clients" -j 1 -T 60 -P 10 \
    -f ~/orders.pgbench lab | tee "$HOME/bench-$clients.txt"
done
```

The first run warms pages. The `-n` flag skips maintenance of pgbench's built-in tables. Run the measured pair three times and record median TPS, average latency and failed transactions for each client count. Reruns overwrite the two text files, so record the values before the next pair. A throughput plateau with rising latency warrants investigation.

During the eight-client run, open a second psql session.

```sql
SELECT application_name, state, wait_event_type, wait_event, count(*)
FROM pg_stat_activity WHERE application_name = 'orders_bench'
GROUP BY 1,2,3,4 ORDER BY 5 DESC;
SELECT n_tup_upd, n_dead_tup, last_autovacuum
FROM pg_stat_user_tables WHERE relid = 'orders.purchase'::regclass;
```

Repeat the first query with `\watch 1` and interrupt with Ctrl-C. Wait events are point-in-time samples. A blank wait can mean a backend is running. Observe dead tuple estimates again after the run. As in load testing on Oracle, a warm-cache local test answers a narrower question than production response time.

**Pass when** you can show two measurements with zero failed transactions and explain one difference using a measured quantity. Recheck the amount sum from lesson 3. The workload changes status, so the sum stays constant. Keep the script for lesson 7. [pgbench options and scripting](https://www.postgresql.org/docs/19/pgbench.html)
