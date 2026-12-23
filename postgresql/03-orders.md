# 03 · Install a reproducible orders schema

**Task.** Install a small application in the existing lab database. PostgreSQL separates the login, the object owner and the schema. An Oracle user normally has a corresponding schema. Here you choose that relationship explicitly.

In psql connected to lab as postgres, install the following dataset. It uses no external download. The single transaction makes a failed installation easy to roll back.

```sql
BEGIN;
CREATE ROLE orders_owner NOLOGIN;
CREATE ROLE orders_app LOGIN;
CREATE SCHEMA orders AUTHORIZATION orders_owner;
SET LOCAL ROLE orders_owner;
CREATE TABLE orders.customer (
    customer_id integer PRIMARY KEY,
    name text NOT NULL
);
CREATE TABLE orders.purchase (
    order_id integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES orders.customer,
    amount numeric(10,2) NOT NULL CHECK (amount > 0),
    status text NOT NULL CHECK (status IN ('new','paid'))
);
INSERT INTO orders.customer
SELECT i, 'Customer ' || i FROM generate_series(1,1000) AS g(i);
INSERT INTO orders.purchase
SELECT i, 1 + ((i-1) % 1000), (1 + i % 200)::numeric, 'new'
FROM generate_series(1,100000) AS g(i);
GRANT USAGE ON SCHEMA orders TO orders_app;
GRANT SELECT ON orders.customer, orders.purchase TO orders_app;
GRANT UPDATE (status) ON orders.purchase TO orders_app;
COMMIT;
ANALYZE orders.customer;
ANALYZE orders.purchase;
```

Set the login password interactively using `\password orders_app` in psql. Keep it for lessons 6 and 9. PostgreSQL's role catalog is cluster-wide. The grants on tables apply inside lab.

## Accept the installation

```sql
SELECT count(*), count(DISTINCT customer_id), sum(amount) FROM orders.purchase;
SELECT count(*) FROM orders.customer;
SELECT tableowner, tablename FROM pg_tables WHERE schemaname = 'orders';
SET ROLE orders_app;
BEGIN;
UPDATE orders.purchase SET status = 'paid' WHERE order_id = 42;
SELECT order_id, status FROM orders.purchase WHERE order_id = 42;
ROLLBACK;
RESET ROLE;
```

**Pass when** you see 100,000 orders, 1,000 distinct customers, a total of 10,050,000.00 and two tables owned by orders_owner. Order 42 returns to its original status. Check `\dp orders.*` and explain why the login can update status but cannot change amount. Keep the data and roles for the rest of the course. [Schemas and ownership](https://www.postgresql.org/docs/19/ddl-schemas.html)
