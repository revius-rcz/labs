# 07 · Explain a slow query and a blocked transaction

**Incident.** A customer lookup is reading far more pages than its result size suggests. Separately, an order update stalls. Decide which problem needs an index and which needs a transaction to end.

## Rank work and compare plans

Run the 60-second pgbench workload from lesson 4 again now that statistics are enabled. In psql take this snapshot before and after the run. Rank by the increase in total time for each queryid. Counters accumulate across sessions. pg_stat_statements is comparable to aggregated V$SQL figures. It does not keep an AWR-style history of intervals or plans.

```sql
SELECT queryid, calls, round(total_exec_time::numeric,1) AS total_ms,
       round(mean_exec_time::numeric,3) AS mean_ms, rows, left(query,80)
FROM pg_stat_statements WHERE dbid = (SELECT oid FROM pg_database WHERE datname='lab')
ORDER BY total_exec_time DESC LIMIT 10;
EXPLAIN (ANALYZE, BUFFERS)
SELECT sum(amount) FROM orders.purchase WHERE customer_id = 42;
CREATE INDEX purchase_customer_idx ON orders.purchase(customer_id);
ANALYZE orders.purchase;
EXPLAIN (ANALYZE, BUFFERS)
SELECT sum(amount) FROM orders.purchase WHERE customer_id = 42;
```

Record scan type, estimated and actual rows at the scan node, shared buffers hit/read and execution time. Expect 100 matching rows. The primary key indexes order_id. A foreign key does not automatically index its referencing column. The new index usually changes a sequential scan to a bitmap or index scan. Compare logical page traffic even if the second run is already cached. EXPLAIN ANALYZE executes the statement. Use read-only SQL here.

## Observe a lock from a third session

In **A** begin the transaction and leave it open:

```sql
BEGIN;
UPDATE orders.purchase SET status='new' WHERE order_id=42;
SELECT pg_backend_pid();
```

In **B** run the following. While the UPDATE waits, switch to **C**.

```sql
BEGIN;
SET LOCAL lock_timeout='2min';
UPDATE orders.purchase SET status='paid' WHERE order_id=42;
```

In **C** find the waiter and blocker:

```sql
SELECT w.pid AS waiter, w.wait_event_type, w.wait_event,
       b.pid AS blocker, b.state, now()-b.xact_start AS blocker_xact_age
FROM pg_stat_activity w
CROSS JOIN LATERAL unnest(pg_blocking_pids(w.pid)) AS p(pid)
JOIN pg_stat_activity b ON b.pid=p.pid;
```

Expect a Lock wait, often on a transaction ID, and A's PID. Run ROLLBACK in A, then ROLLBACK in B. If the timeout elapsed first, roll back B before retrying. Query C again. It should return no row for this pair.

## Observe MVCC maintenance

```sql
SELECT n_live_tup,n_dead_tup,last_autovacuum,last_analyze
FROM pg_stat_user_tables WHERE relid='orders.purchase'::regclass;
VACUUM (VERBOSE, ANALYZE) orders.purchase;
SELECT pg_size_pretty(pg_total_relation_size('orders.purchase'));
```

Ordinary VACUUM allows space to be reused. The relation file can remain the same size. A long-running snapshot can delay removal of old row versions. Compare this storage model with Oracle undo retention. **Pass when** you can defend the index with page counts and identify the blocking PID before releasing the transaction. [EXPLAIN](https://www.postgresql.org/docs/19/using-explain.html) · [Activity and wait events](https://www.postgresql.org/docs/19/monitoring-stats.html)
