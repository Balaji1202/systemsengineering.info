# Reliability

A checkout calls a payment provider, a database, and an email sender. One day the email sender hangs. Should customers stop being able to pay? No: the payment should go through and the receipt can follow later. **Reliability** is that attitude, applied to disks, machines, networks, and people: the system keeps doing the right thing even when parts of it go wrong.

This article opens the part of the course about **why** systems behave the way they do, and in particular how they fail. That's what lets you predict the behavior of a design you've never run, which is most of what a design review is. The chapters follow the ideas in Martin Kleppmann's *Designing Data-Intensive Applications* (DDIA). You don't need the book: each article explains the idea, then lets you measure it. One question drives the whole part: **what breaks?** What happens if this component is slow, gone, or does the work twice?

```smart header="Reading DDIA alongside"
If you read the book too, one habit makes it stick far better than highlighting: after each section, close the book and write three lines in your own words: the idea, an example, and what it means for a design.
```

## Faults and failures

Two words that sound alike mean different things, and keeping them apart prevents a lot of sloppy arguments:

- A **fault** is one component deviating from its spec: a disk dies, a request times out, a process throws.
- A **failure** is the system as a whole no longer giving users the service they need.

You can't prevent faults. You can design so that faults don't become failures. That's **fault tolerance**, and it's always *for specific faults*. "Our checkout is reliable" means nothing. "Checkout keeps working if one app server or one availability zone dies, but not if Postgres's disk fills up" is something a reviewer can check. (An **availability zone** is one data center, or a cluster of nearby ones, with its own power and network; a cloud region has several, so a fire or power cut in one leaves the others running.)

## Three kinds of faults

**Hardware faults** are random and mostly independent: a disk fails, a machine loses power, a network card flaps. Redundancy handles them well. Run two or three copies, and the chance that all of them break at the same moment is tiny.

**Software faults** are **correlated**. A bug that crashes your service on a certain input crashes *every* instance that receives it. A memory leak that kills a process after 30 days kills all of them around day 30, because they were all started by the same deploy. A bad config pushed everywhere breaks everywhere. Redundancy doesn't help, because every copy shares the defect. This is why most big outages come from software and configuration changes, not from hardware.

**Human faults** are, in practice, the leading cause of outages. People make mistakes, especially under pressure at 3 a.m. Blame doesn't fix that; design does:

- Make mistakes **hard**: confirmations for destructive actions, narrow permissions, staged rollouts.
- Make them **reversible**: fast rollback, backups that have actually been restored.
- Make them **visible**: monitoring, alerts, audit logs.

## The arithmetic of redundancy

Say one server is up 99% of the time, and failures are independent. Three servers are all down at once with probability:

```
0.01 × 0.01 × 0.01 = 0.000001
```

So the trio is up 99.9999% of the time: six nines. Now suppose a single bad deploy can take all three down. Then the faults aren't independent, the multiplication no longer applies, and you're back to 99% or worse.

**Redundancy multiplies reliability only against independent faults.** That one sentence explains a lot of practices you'll meet later: canary deploys that change one instance first, replicas in different availability zones, and staged config rollouts ([deployment strategies](info:deployment-strategies)). They all exist to keep faults independent.

Availability targets turn into a budget of allowed downtime:

| Availability | Downtime per year | Per 30-day month |
|---|---|---|
| 99% | 3.65 days | 7.2 hours |
| 99.9% | 8.8 hours | 43 minutes |
| 99.99% | 53 minutes | 4.3 minutes |
| 99.999% | 5.3 minutes | 26 seconds |

Each extra nine cuts the budget by ten, and costs far more than ten times as much: more redundancy, more automation, faster detection, and much more testing. That's why you pick a target on purpose instead of promising "always on". [SLOs and error budgets](info:slos) turn this table into an operational tool.

```smart header="Availability of things in a chain"
Components that a request needs *in series* multiply the other way. A request that needs an API server (99.9%), Postgres (99.9%), and Redis (99.9%) is available at most 0.999³ ≈ 99.7%: worse than any one of them. Every dependency you add to the critical path lowers the ceiling.
```

## Durability is a separate promise

**Availability** asks: does the service answer? **Durability** asks: is the data I was told was saved still there afterwards? You can lose either without the other. A database can be down for an hour and lose nothing; it can also stay up and quietly lose the last second of writes.

You saw the tool that protects durability in [crash safety](info:crash-safety): the write-ahead log, flushed to disk before a commit is acknowledged. Postgres lets you weaken that per session with `synchronous_commit = off`: the server acknowledges the commit *before* the log is flushed, and a background writer flushes it a moment later. Let's measure what that buys and what it costs.

Start a throwaway Postgres you're happy to kill (not your `se-postgres`):

```bash
docker run -d --name crash-pg -e POSTGRES_PASSWORD="$PGPASSWORD" -p 127.0.0.1:5433:5432 postgres:18
docker exec crash-pg psql -U postgres -c "CREATE TABLE payments (id bigserial PRIMARY KEY, amount_cents int NOT NULL)"
```

The client inserts payments one at a time, and prints each id **only after** the database confirmed the commit. Every printed id is a promise: "this payment is saved."

```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;

public class AckWriter {
    public static void main(String[] args) throws Exception {
        String url = "jdbc:postgresql://localhost:" + args[0] + "/postgres";
        String mode = args[1];   // "on" or "off"
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            db.createStatement().execute("SET synchronous_commit = " + mode);
            PreparedStatement insert = db.prepareStatement(
                    "INSERT INTO payments (amount_cents) VALUES (?) RETURNING id");
            while (true) {
                insert.setInt(1, 1999);
                try (ResultSet rs = insert.executeQuery()) {   // autocommit: each insert is its own transaction
                    rs.next();
                    System.out.println(rs.getLong(1));        // printed only after the commit was acknowledged
                }
            }
        }
    }
}
```

Run it for three seconds, then kill the database the hard way (`docker kill` sends `SIGKILL`: no clean shutdown), restart it, and count:

```bash
java -cp lib/postgresql-42.7.15.jar AckWriter.java 5433 off > acked.txt &
sleep 3
docker kill crash-pg
docker start crash-pg && sleep 3
wc -l < acked.txt
docker exec crash-pg psql -U postgres -tA -c "SELECT count(*) FROM payments"
```

The writer dies with a connection error when the database does; that's expected. Run it once with `on` and once with `off`, and empty the table between runs with `docker exec crash-pg psql -U postgres -c "TRUNCATE payments"`. (The JDBC driver jar is the one from [SQL from Java](info:sql-from-java#the-driver), in a `lib` folder.) On a MacBook (Apple M5, Docker Desktop), two runs of each setting gave:

```
synchronous_commit=on : acknowledged  6,963, rows after restart  6,963 -> lost 0
synchronous_commit=on : acknowledged  4,423, rows after restart  4,423 -> lost 0
synchronous_commit=off: acknowledged 47,884, rows after restart 46,865 -> lost 1,019
synchronous_commit=off: acknowledged 32,385, rows after restart 31,148 -> lost 1,237
```

With the default, nothing was lost. (You may even see one row *more* than was acknowledged: a commit that finished just as the database died, before its reply reached the client. That's not a loss: the client was never told either way.) With `off`, the client got through about seven times as many inserts in the same three seconds, and **over a thousand payments it had been told were saved simply don't exist**. The table isn't corrupted. The last fraction of a second of acknowledged work is gone, and nothing tells you so.

Your numbers will differ: the loss window is the time between acknowledgement and the background flush. PostgreSQL documents it as up to three times `wal_writer_delay`, which is 200 ms by default, so up to about 0.6 seconds of commits. A faster machine fits more commits into that window, so it loses more rows per crash, not fewer.

```warn header="Faster acknowledgement is a durability decision"
`synchronous_commit = off` is a legitimate choice for some data (page-view counters, analytics events) and a disaster for others (payments, orders). The setting can be changed per transaction, so you can keep the default for money and relax it for clickstream. Make that choice explicitly, per kind of data, and write it down.
```

When you're done: `docker rm -f crash-pg`.

Reliability work is largely this habit: for each piece of data, ask **how much loss can we tolerate, and what are we paying for the guarantee?**

## What goes wrong in real systems

- **Claiming reliability without naming the faults** it covers.
- **Redundancy against correlated faults:** three replicas running the same buggy build.
- **Untested backups.** A backup you've never restored is a hope, not a backup.
- **Confusing availability with durability:** "the database never went down" says nothing about lost writes.
- **Single points of failure hiding in plain sight:** one DNS provider, one TLS certificate, one person who knows how to deploy.

## Summary

- A fault is one part misbehaving; a failure is the whole system letting users down. Design so faults don't become failures, and name which faults you tolerate.
- Hardware faults are mostly independent, so redundancy works. Software and configuration faults are correlated, so redundancy doesn't. Humans cause most outages; design makes their mistakes hard, reversible, and visible.
- Redundancy multiplies availability only against independent faults. Each extra nine of availability cuts the downtime budget by ten.
- Durability (acknowledged data survives) is a different promise from availability (the service answers).
- `synchronous_commit = off` made inserts about seven times faster and lost over a thousand acknowledged rows in a crash. Choose the guarantee per kind of data.
