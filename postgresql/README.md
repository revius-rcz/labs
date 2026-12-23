# PostgreSQL operations for Oracle DBAs

Start with the same question you would ask on an Oracle on-call shift: *which instance am I connected to, what is it doing, and can I recover the data?* You will build a small order-processing database, investigate its workload, move the writer between two VMs, and recover a committed transaction to a separate instance.

## Build the first node

Follow the repository's [Incus host setup](../incus/host_config.md) and [PostgreSQL VM recipe](../incus/postgresql.md). Use a dedicated lab VM named `pg-a` (or substitute your existing lab VM name in the **host** commands). Keep the recipe's Ubuntu 26.04, PGDG PostgreSQL 19, cluster `19/main`, and database `lab`. Choose an available static IPv4 address on your own bridge. Lessons 1–7 need only this VM. The [Incus reference](../incus/incus.md) covers shells, snapshots and log access.

| Machine | Role at the start | When needed |
| --- | --- | --- |
| pg-a | First database server, port 5432 | 1–15 |
| pg-b | Fresh VM from the same recipe, becomes a physical standby | 8–15 |
| pg-edge | Client, PgBouncer and HAProxy | 9–10 and patch verification |

Check available host resources before building all three VMs. The recipe assigns 2 vCPUs and 2 GiB per VM. Allow disk space on pg-a for the dataset, WAL and multiple backups, on pg-b for both the live and retained data directories, and on pg-edge for a repository copy and the restored instance. Keep these machines on a private lab bridge.

## Where to run commands

From the Incus **host**, open a guest root shell with `incus exec pg-a -- bash -l`. Examples labelled **root** run there. For **postgres shell**, enter `su - postgres` inside that guest. For **psql**, start `psql -X -v ON_ERROR_STOP=1 -d lab` in the postgres shell. Use `\q` to leave psql and `exit` to leave a shell. Open additional terminals when the exercise asks for concurrent sessions. Unless a lesson names a different database or machine, work on pg-a in lab. Commands assume Bash and the fresh state produced by preceding lessons. Run creation and data-loading blocks once.

Before changing a service, check `hostname`, `pg_lsclusters`, and the target database. For experiments on a single standalone VM you can take a clean, stopped [Incus snapshot](../incus/incus.md#take-a-snapshot-before-a-lab-change). Once replication starts, restoring one node's snapshot can put it on a divergent timeline. Rebuild a standby from the active primary as in lesson 10.

## Course map

| Lesson | Evidence to collect |
| --- | --- |
| [01 · Architecture and configuration](01-architecture.md) | Map one session to an OS process and explain when a setting takes effect. |
| [02 · Working in psql](02-psql.md) | Run a repeatable script and recognize an aborted transaction. |
| [03 · Install the orders schema](03-orders.md) | Verify row counts, ownership and order totals. |
| [04 · Generate workload](04-workload.md) | Compare a one-client baseline with concurrent transactions. |
| [05 · Extensions](05-extensions.md) | Find the difference between installed files, a loaded library and a database extension. |
| [06 · Client authentication](06-hba.md) | Predict the first matching HBA rule and prove it with a fresh connection. |
| [07 · Performance investigation](07-performance.md) | Explain a plan change and identify a blocking session. |
| [08 · Physical replication with repmgr](08-replication.md) | Confirm WAL replay and read a committed marker on the standby. |
| [09 · PgBouncer and HAProxy](09-proxy.md) | Route an application transaction through a bounded pool to the writer. |
| [10 · Switchover and failover](10-role-changes.md) | Measure service recovery and rebuild the former primary. |
| [11 · Backup and WAL archiving](11-backup.md) | Produce logical, full and differential backups and prove WAL archival. |
| [12 · Restore and point-in-time recovery](12-restore.md) | Recover a row lost on the source and reject a later transaction on the restored instance. |
| [13 · Audit with pgAudit](13-audit.md) | Trace a DDL operation and a write to their audit records. |
| [14 · Security and privileges](14-security.md) | Prove effective privileges, default grants and transport settings. |
| [15 · Minor-version patching](15-patching.md) | Rehearse a rolling update and verify versions, routing and replay. |

Use the evidence column as your shift handover. Record the command, observed result and your interpretation. For HA and recovery exercises also record the last acknowledged transaction and the first successful post-recovery write. The difference between a process being up and the application working is measurable in this lab.
