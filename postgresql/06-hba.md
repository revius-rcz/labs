# 06 · Predict and test an HBA decision

**Incident.** A password is known to work, but a new client gets rejected. Oracle Net access controls, authentication and object grants have separate counterparts here. The listener address determines reachability. pg_hba.conf selects authentication from the first matching record. SQL privileges decide what an authenticated role can do.

## Establish two independent paths

Keep one administrative psql connection open through the Unix socket. Run:

```sql
SHOW listen_addresses;
SHOW hba_file;
SHOW password_encryption;
SELECT rule_number, type, database, user_name, address, auth_method, error
FROM pg_hba_file_rules ORDER BY rule_number;
```

From another shell on pg-a run `psql -X -h 127.0.0.1 -U orders_app -d lab -W -c 'SELECT current_user, inet_client_addr()'`. Use the password from lesson 3. Expect orders_app and 127.0.0.1. Over the administrative Unix socket, inet_client_addr() returns NULL. If the TCP test fails, inspect the server log and the matching IPv4 rule before proceeding.

## Reject one precise connection

As root on pg-a, save the original file and insert a narrowly scoped rule above the existing records. Use a fresh backup filename if repeating the lab.

```bash
hba=/etc/postgresql/19/main/pg_hba.conf
cp -p --no-clobber "$hba" "$hba.before-l06"
sed -i '1i host lab orders_app 127.0.0.1/32 reject' "$hba"
```

In the open admin session check `SELECT * FROM pg_hba_file_rules WHERE error IS NOT NULL;`. Expect no rows. Run `SELECT pg_reload_conf();` and repeat the **new TCP connection**. It should report an HBA rejection. Existing sessions continue. Replace the first rule with SCRAM, then reload and retry:

```bash
sed -i '1c host lab orders_app 127.0.0.1/32 scram-sha-256' "$hba"
pg_ctlcluster 19 main reload
```

Connect once with an incorrect password and once with the correct one. The error now identifies password authentication. A later rule is never tried after a matching rule's authentication fails.

Restore the file with `cp -p "$hba.before-l06" "$hba"`, run `pg_ctlcluster 19 main reload` and repeat the successful TCP test. The next lessons add their own precise rules.

**Pass when** you have observed success, rule rejection and password rejection and can explain why the administrative connection remained usable. Use `\dp orders.*` to identify the separate authorization layer. [Client authentication records](https://www.postgresql.org/docs/19/auth-pg-hba-conf.html)
