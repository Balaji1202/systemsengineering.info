# Failover, split brain, and conflicts

Think of Google Docs or Figma: several people edit the same document at once, maybe offline, and the app merges their edits. Or an offline-first mobile app that syncs when it's back online. Both accept writes in more than one place at the same time, and both have to resolve **conflicts**.

This article covers its backend forms: what happens when the leader of a [replicated database](info:replication) dies, what goes wrong when two servers both think they're the leader, and how systems that accept writes in several places decide who wins.

## Failover

When the leader fails, a follower has to take over. That's **failover**, and it has three steps:

1. **Detect** that the leader has failed. In practice this means a timeout: it hasn't answered health checks for N seconds.
2. **Choose** a new leader, usually the most up-to-date follower, and **promote** it so it accepts writes.
3. **Reconfigure** clients and the other followers to use the new leader.

It can be done by a person or by automation (Patroni is a common tool for Postgres; managed databases do it for you). Each step can go wrong, and the first lesson is about data.

## What failover loses

Use the `pg-primary` and `pg-replica` containers from [replication](info:replication), and the `AckWriter` program from [reliability](info:reliability), which inserts payments one at a time and prints each id only after the commit is acknowledged. Create its table on the primary:

```bash
docker exec pg-primary psql -U postgres -c "CREATE TABLE payments (id bigserial PRIMARY KEY, amount_cents int NOT NULL)"
docker exec pg-primary psql -U postgres -c "CREATE TABLE load_gen (id bigint, pad text)"
```

Keep the primary busy with bulk inserts from four background loops, so the replica falls behind. Then start the writer, and two seconds later, kill the primary:

```bash
for j in 1 2 3 4; do
  (for i in $(seq 1 10); do
     docker exec pg-primary psql -q -U postgres \
       -c "INSERT INTO load_gen SELECT g, repeat('x', 500) FROM generate_series(1, 400000) g"
   done) &
done
sleep 2

java -cp lib/postgresql-42.7.15.jar AckWriter.java 5433 on > acked.txt &
sleep 2
docker exec pg-primary psql -tA -U postgres -c \
  "SELECT pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)) FROM pg_stat_replication"
docker kill pg-primary
```

Now promote the replica and count what it has:

```bash
docker exec pg-replica psql -U postgres -c "SELECT pg_promote()"
wc -l < acked.txt
docker exec pg-replica psql -U postgres -tA -c "SELECT count(*), max(id) FROM payments"
```

Two runs on a laptop, with the replica 700 to 800 MB of WAL behind when the writer started. The first run:

```
353
237|237
```

The client was told "committed" for 353 payments; the promoted replica has 237. **116 are gone.** The second run printed `361` and `163|163`: 198 lost.

The lag query just before the kill tells you how many to expect. On a faster machine the replica keeps up better: one run with the replica about 20 MB behind printed `364` and `362|362`, so 2 were lost. If you lose none, add more background loops. Any number above zero is the point.

**Every one of those payments was acknowledged.** The application told a customer "paid", and the new primary has never heard of it. With asynchronous replication, that's the deal: the old primary confirmed commits that hadn't reached the replica yet, and they died with it.

```smart header="When nothing is lost"
Run the same test without the bulk load and you'll probably lose nothing: on an idle local network the replica is only microseconds behind. That's what makes this dangerous. Failover works perfectly in a quiet test, and loses data in production, where failures tend to happen under heavy load.
```

The loss is also permanent in a subtle way. If the old primary is repaired and restarted, those payments exist only there, and the two databases have **diverged**. The old primary can't simply rejoin as a replica (Postgres's `pg_rewind` can rewind it, discarding exactly those writes). And the new primary will reuse their ids: one more insert on the promoted replica got id 187, while the old primary had already handed out ids up to 361. Anything outside the database that recorded one of those ids, such as an email receipt, a cache entry, or a message to another service, now points at a different payment.

Teams make this decision in advance, per kind of data: accept the loss, replicate synchronously, or reconcile the old leader's extra writes by hand.

## The price of synchronous replication

The old primary is dead and the replica is now a primary of its own, so rebuild the pair first: `docker rm -f pg-primary pg-replica`, then repeat the steps in [run a replica](info:replication#run-a-replica) and create the `payments` table again.

Synchronous replication prevents that loss, and brings a failure mode of its own. On the primary, require a synchronous replica, stop the replica, and try to commit:

```bash
docker exec pg-primary psql -U postgres \
  -c "ALTER SYSTEM SET synchronous_standby_names = '*'" -c "SELECT pg_reload_conf()"
docker stop pg-replica
docker exec pg-primary psql -U postgres -c "\timing on" -c "INSERT INTO payments (amount_cents) VALUES (2500)" &
sleep 5
docker exec pg-primary psql -U postgres \
  -c "SELECT wait_event, state FROM pg_stat_activity WHERE query LIKE 'INSERT%'" \
  -c "SELECT count(*) FROM payments WHERE amount_cents = 2500"
```

```
 wait_event | state  
------------+--------
 SyncRep    | active

 count 
-------
     0
```

The insert is stuck in `SyncRep`, waiting for a replica that isn't there, and it would wait forever. Other sessions can't see the row yet, which protects them from reading data that might still be lost. Removing the requirement releases it:

```bash
docker exec pg-primary psql -U postgres \
  -c "ALTER SYSTEM RESET synchronous_standby_names" -c "SELECT pg_reload_conf()"
```

```
INSERT 0 1
Time: 5043.765 ms (00:05.044)
```

Start the replica again with `docker start pg-replica`; the next article uses the pair.

With one required synchronous replica, losing **either** machine stops writes: you've made the system less available in exchange for durability. That's why production setups list several replicas and wait for any one of them (`synchronous_standby_names = 'ANY 1 (replica_a, replica_b)'`).

## Split brain

The most dangerous failover failure is **split brain**: two servers both believe they're the leader, and both accept writes.

It happens when the old leader wasn't dead, only **slow or cut off**. A long garbage-collection pause, an overloaded disk, or a network partition makes it miss health checks. The failover system promotes a follower. Then the old leader recovers, still believes it's the leader, and keeps accepting writes from the clients that can reach it. Now there are two diverging copies of the truth, and merging them afterwards is manual, painful, and sometimes impossible.

The defenses:

- **Fencing:** make sure the old leader *can't* write once a new one is promoted. Kill it ("shoot the other node in the head", STONITH), cut its network or storage access, or have the storage itself reject writes from an outdated leader. [Process pauses and fencing](info:process-pauses-fencing) covers fencing tokens, which do this precisely.
- **A majority vote** to decide who the leader is, so two leaders can never both win an election. That's what [consensus](info:consensus) algorithms such as [Raft](info:raft) provide.
- **Not automating failover** where a wrong promotion is worse than a few minutes of downtime, and letting a person decide.

Split brain after a false failure detection is behind many well-known incidents ([incident case studies](info:incident-case-studies)).

## More than one leader

Single-leader replication sends all writes to one place. Two other designs don't.

**Multi-leader replication:** several nodes accept writes and replicate to each other. Typical uses: one leader per data center, so writes are local and the system survives losing a whole data center; and offline-first apps, where every device is effectively a leader. The price is **write conflicts**: two people change the same record at the same time in different places.

**Leaderless replication** (the Dynamo design, used by Cassandra and ScyllaDB): any replica accepts writes. The client sends each write to several replicas and reads from several, using **quorums**. With `n` replicas, a write must be acknowledged by `w` of them and a read must ask `r` of them. If

```
w + r > n
```

then every set of `r` replicas you read from overlaps every set of `w` replicas that took the latest write, so at least one of them has it. With `n = 3, w = 2, r = 2`, reads and writes both keep working with one replica down. Quorums make stale reads much less likely, but don't rule them out entirely: concurrent writes, a write that failed on some replicas but succeeded on others, and "sloppy" quorums can all still return old values.

## Resolving conflicts

When two writes to the same data happen concurrently, something has to decide the outcome:

- **Last write wins (LWW):** keep the write with the later timestamp. Simple, and it **silently throws data away**: if two users edit at the same moment, one edit vanishes. Worse, clocks on different machines disagree, so "later" may be wrong ([clocks](info:clocks)).
- **Merge:** combine both changes, for example by taking the union of two shopping carts.
- **Ask the application or the user:** keep both versions and let business rules or a "resolve conflict" screen decide, as Git does.
- **CRDTs** (conflict-free replicated data types) and **operational transformation:** data structures and algorithms designed so concurrent edits always merge to the same result, in any order. They're behind collaborative editors (Figma uses CRDT-inspired techniques; libraries like Automerge and Yjs are CRDTs).

Last-write-wins also happens with a single database: two people open the same form, both save, and the second silently overwrites the first. The version check from [optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html) turns that silent overwrite into a detected conflict.

## What goes wrong in real systems

- **Promoting a lagging follower,** losing acknowledged writes, and reusing their ids.
- **Split brain** after a slow leader is declared dead.
- **One required synchronous replica,** so losing either machine stops writes.
- **Last-write-wins on unsynchronized clocks,** silently dropping updates.
- **A failover that was never tested.** The first test is the real incident.

## Summary

- Failover detects a dead leader (by timeout), promotes a follower, and redirects clients.
- With asynchronous replication, failover loses commits the old leader acknowledged but hadn't sent: 116 and 198 acknowledged payments in two runs under heavy load, and zero in a quiet test.
- Synchronous replication prevents that loss, but a required replica that's down blocks every commit. Wait for any one of several replicas.
- Split brain is two leaders accepting writes after a false failure detection. Prevent it with fencing and majority-based leader election.
- Multi-leader and leaderless systems accept writes in several places; quorums with w + r > n make reads overlap the latest write.
- Concurrent writes need a conflict policy: last write wins (loses data), merge, ask the user, or CRDTs.
