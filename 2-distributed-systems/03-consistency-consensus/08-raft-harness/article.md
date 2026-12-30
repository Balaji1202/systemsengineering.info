deep: true

---

# A Raft test harness

This is a deep dive: over the next five articles we build Raft in Java, on top of [the Raft overview](info:raft), and then break it on purpose. You can skip all of them and continue with [the log abstraction](info:log-abstraction).

Code that depends on time and the network is hard to test against the real ones: failures are rare and can't be repeated. The fix is to replace the unreliable outside world with one you control, a fake clock and a fake network, so failures become repeatable inputs instead of rare accidents. We'll do that for Raft. Tested over real sockets, a consensus algorithm is slow to test and its failures almost impossible to reproduce. So we build a **simulated network** inside one Java program, where messages travel with random delays, links can be cut, and nodes crash and restart with their disk intact, plus an **observer** that checks Raft's safety properties while the cluster runs. The Raft code is a few hundred lines; the harness is what lets you trust it.

## One thread, virtual time

How do you run five nodes in one process? There are two reasonable choices.

**Real threads.** Each node gets a thread for its timers, and every message is handled on a virtual thread. That's close to a real server, but every node needs a lock, and two nodes calling each other while holding their own locks deadlock. Worse, the run depends on how the operating system schedules threads, so a failing run can't be replayed.

**A discrete-event simulation.** One thread, one queue of events ordered by **virtual time**. Sending a message schedules its delivery 1 to 3 virtual milliseconds later; a timer schedules an alarm. The loop pops the earliest event, sets the clock to its time, and runs it. Nothing ever runs concurrently.

We'll use the simulation, for three reasons:

- **Determinism.** All randomness (delays, election timeouts, which node crashes) comes from one `Random` with one seed. The same seed gives exactly the same run, event for event. A bug found once can be replayed forever.
- **Speed.** Virtual time doesn't wait. In the [fault injection](info:fault-injection) article, ten simulated seconds of chaos with four clients take a few tens of milliseconds of real time on a laptop, so a thousand of them run in seconds.
- **No locks.** Every handler runs alone, so the code reads like the paper's Figure 2, without lock discipline and without the deadlocks that come with it.

The cost: the nodes don't run real network code, and the simulation can't find races inside a node. It tests the **algorithm**, not a production server. FoundationDB made this approach famous as "deterministic simulation testing"; TigerBeetle uses it too.

```smart header="If you choose threads"
If you build it with threads instead, the rule is: **never call the network while holding the node's lock.** Copy what you need under the lock, release it, make the call, re-lock, and check that the world didn't change while you were away (same term, same role). On JDK 21 to 23 there's a second reason: a virtual thread blocked inside `synchronized` pins its carrier thread. JDK 24 removed most of that pinning (JEP 491), but the deadlock argument stands. See [virtual threads](https://balaji1202.github.io/java.info/virtual-threads.html).
```

## The project

Everything lives in one folder, `raft/`, with one top-level type per file (plus small records). Compile and run with:

```bash
javac -d out *.java
java -cp out HarnessTests
```

`Node.java` calls methods that the next three articles write (`resetElectionTimer`, `propose`, `onVote` and the rest), so the project compiles only once you've added the code from [leader election](info:leader-election), [log replication](info:log-replication) and [Raft safety](info:raft-safety). Write the files from this article now, and run `HarnessTests` and the test class of each article when you reach the end of Raft safety. Each later article runs its own test class the same way: `java -cp out ElectionTests`, and so on.

The files we write in this article:

| File | What it is |
|---|---|
| `Sim.java` | the event loop and the seeded random generator |
| `Message.java` | log entries, roles, and the four message types |
| `Network.java` | delays, loss, duplication, partitions |
| `Observer.java` | the cross-node safety checks |
| `StateMachine.java` | what the log drives |
| `Bugs.java` | switches that remove one rule each, for later articles |
| `Node.java` | the node's state and life cycle (the Raft logic comes in the next articles) |
| `Cluster.java` | creates everything, finds the leader, submits client commands |

## The simulator

```java
import java.util.PriorityQueue;
import java.util.Random;
import java.util.function.BooleanSupplier;

/** A single-threaded discrete-event simulator: virtual time, one event at a time. */
final class Sim {
    private record Event(long time, long seq, Runnable action) {}

    private final PriorityQueue<Event> queue = new PriorityQueue<>((a, b) ->
            a.time() != b.time() ? Long.compare(a.time(), b.time()) : Long.compare(a.seq(), b.seq()));
    private long seq;
    private long now;            // virtual milliseconds since the start
    final Random random;         // the ONLY source of randomness in the whole simulation

    Sim(long seed) {
        random = new Random(seed);
    }

    long now() {
        return now;
    }

    /** Schedules an action to run delayMs from now. */
    void after(long delayMs, Runnable action) {
        queue.add(new Event(now + delayMs, seq++, action));
    }

    /** Runs events in time order for the given amount of virtual time. */
    void runFor(long ms) {
        runUntil(() -> false, ms);
    }

    /** Runs events until the condition holds or the timeout passes. Returns whether it holds. */
    boolean runUntil(BooleanSupplier done, long timeoutMs) {
        long end = now + timeoutMs;
        while (!done.getAsBoolean()) {
            if (queue.isEmpty() || queue.peek().time() > end) {
                now = end;
                return false;
            }
            Event e = queue.poll();
            now = e.time();
            e.action().run();
        }
        return true;
    }
}
```

Two details matter. Events at the same virtual time run in the order they were scheduled (`seq`), so there's no hidden source of nondeterminism. And `Sim.random` is the **only** randomness anywhere: no `Math.random()`, no `ThreadLocalRandom`, no `System.nanoTime()` in node code.

## Messages

Each RPC argument and reply is an immutable record.

```java
import java.util.List;

/** One log entry: the term in which a leader created it, and the command. */
record Entry(int term, String cmd) {}

enum Role { FOLLOWER, CANDIDATE, LEADER }

/** Everything that travels over the simulated network. */
sealed interface Message {}

record RequestVote(int term, int candidate, int lastIndex, int lastTerm) implements Message {}

record Vote(int term, boolean granted) implements Message {}

record AppendEntries(int term, int leader, int prevIndex, int prevTerm,
                     List<Entry> entries, int leaderCommit) implements Message {}

record AppendReply(int term, boolean success, int matchIndex, int conflictIndex) implements Message {}
```

`Message` is a sealed interface, so a `switch` over a message must handle all four types, and the compiler tells us if we forget one.

Messages are one-way. In the paper, an RPC is a call with a reply; here a reply is just another message, sent back later. That's closer to a real network, and it forces us to handle replies that arrive late, twice, or after the sender has moved on to a newer term.

## The network

```java
/** Delivers messages between nodes with random delay, loss, duplication and partitions. */
final class Network {
    private final Sim sim;
    private final boolean[][] blocked;     // blocked[a][b]: messages from a to b are dropped
    private Node[] nodes;
    double lossRate = 0;                   // fraction of messages lost
    double duplicateRate = 0;              // fraction of messages delivered twice
    long sent;                             // messages handed to the network

    Network(Sim sim, int n) {
        this.sim = sim;
        this.blocked = new boolean[n][n];
    }

    void attach(Node[] nodes) {
        this.nodes = nodes;
    }

    void send(int from, int to, Message m) {
        sent++;
        deliver(from, to, m);
        if (duplicateRate > 0 && sim.random.nextDouble() < duplicateRate) deliver(from, to, m);
    }

    private void deliver(int from, int to, Message m) {
        if (blocked[from][to]) return;                                         // cut link: lost
        if (lossRate > 0 && sim.random.nextDouble() < lossRate) return;        // unlucky: lost
        long delay = 1 + sim.random.nextInt(3);                                // 1 to 3 ms
        sim.after(delay, () -> {
            if (!blocked[from][to]) nodes[to].receive(from, m);              // cut while in flight?
        });
    }

    /** Blocks every link between nodes in different groups. */
    void partition(int[]... groups) {
        heal();
        int[] group = new int[blocked.length];
        for (int g = 0; g < groups.length; g++) {
            for (int node : groups[g]) group[node] = g;
        }
        for (int a = 0; a < blocked.length; a++) {
            for (int b = 0; b < blocked.length; b++) blocked[a][b] = group[a] != group[b];
        }
    }

    /** Blocks one direction only: an asymmetric partition. */
    void block(int from, int to) {
        blocked[from][to] = true;
    }

    void heal() {
        for (boolean[] row : blocked) java.util.Arrays.fill(row, false);
    }

    boolean isBlocked(int from, int to) {
        return blocked[from][to];
    }
}
```

The link is checked twice: when the message is sent, and again when it would arrive. A partition that forms while a message is in flight drops it. Because a reply is a separate message, a request can arrive and be processed while its reply is lost: the "operation happened but the sender doesn't know" case from [unreliable networks](info:unreliable-networks), for free.

## The observer

In production no one sees all the nodes at once. In a simulation we can, which is why it finds bugs that deployments hide. Raft's two most important safety properties can be checked by watching every node:

- **Election safety:** at most one leader per term.
- **State machine safety:** if any node applies an entry at index *i*, no node ever applies a different entry at *i*.

```java
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Sees every node at once and records violations of Raft's safety properties. */
final class Observer {
    private final Map<Integer, Integer> leaderOfTerm = new HashMap<>();
    private final Map<Integer, String> appliedAt = new HashMap<>();   // index -> "term/cmd", first seen
    final List<String> violations = new ArrayList<>();
    int elections;

    void leader(int term, int id) {
        elections++;
        Integer prev = leaderOfTerm.putIfAbsent(term, id);            // keep the FIRST leader as the truth
        if (prev != null && prev != id) {
            violations.add("ELECTION SAFETY: term " + term + " has two leaders (" + prev + " and " + id + ")");
        }
    }

    void applied(int node, int index, Entry e) {
        String value = e.term() + "/" + e.cmd();
        String prev = appliedAt.putIfAbsent(index, value);             // keep the FIRST value as the truth
        if (prev != null && !prev.equals(value)) {
            violations.add("STATE MACHINE SAFETY: index " + index + " applied as '" + prev + "' and '" + value + "'");
        }
    }
}
```

`putIfAbsent` matters: the observer keeps the **first** value it saw as the truth. An observer that overwrote its reference would compare later values against an already-wrong one, and the number of violations would depend on the order. A checker that moves its own goalposts is a checker bug.

## The state machine

For now the log drives the simplest state machine possible: a list of every applied command, in order. Comparing these lists across nodes tells us whether the replicas agree. The [key-value store](info:raft-kv-store) article replaces it with something useful.

```java
import java.util.ArrayList;
import java.util.List;

/** What the replicated log drives. apply must be deterministic. */
interface StateMachine {
    String apply(String command);
}

/** The simplest state machine: remember every command, in order. */
final class CommandList implements StateMachine {
    final List<String> commands = new ArrayList<>();

    @Override
    public String apply(String command) {
        commands.add(command);
        return "ok";
    }
}
```

## Bug switches

Later articles remove one Raft rule at a time to see what breaks. The switches, all off by default:

```java
/** Debug switches that remove one Raft rule each. All false = correct Raft. */
final class Bugs {
    static boolean NO_ELECTION_RESTRICTION;   // grant votes whatever the candidate's log
    static boolean COMMIT_WITH_TWO;           // "committed" once two nodes have it, not a majority
    static boolean COMMIT_OLD_TERMS;          // count replicas for entries of earlier terms (Figure 8)
    static boolean FORGET_VOTE_ON_RESTART;    // votedFor is not persisted
    static boolean TRUNCATE_ON_EVERY_APPEND;  // cut the log after every AppendEntries, conflict or not
    static boolean SLOW_REPAIR;               // ignore the follower's conflict hint

    static void reset() {
        NO_ELECTION_RESTRICTION = COMMIT_WITH_TWO = COMMIT_OLD_TERMS = false;
        FORGET_VOTE_ON_RESTART = TRUNCATE_ON_EVERY_APPEND = SLOW_REPAIR = false;
    }
}
```

## The node

Here is the node's state and life cycle. The four message handlers are written in [leader election](info:leader-election) and [log replication](info:log-replication).

```java
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Supplier;

/** One Raft node. Every method runs on the simulator's single thread, so there are no locks. */
final class Node {
    static final int HEARTBEAT_MS = 50;
    static final int MAX_BATCH = 100;          // entries per AppendEntries

    final int id, n;
    private final Sim sim;
    private final Network net;
    private final Observer observer;
    private final Supplier<StateMachine> newStateMachine;
    int electionMin = 150, electionMax = 300;  // election timeout range, ms
    boolean appendNoOp = true;                 // a new leader appends an empty entry in its term

    // Persistent state: on disk in a real node, so it survives a crash.
    int currentTerm = 0;
    int votedFor = -1;                                                   // -1: no vote in this term
    final List<Entry> log = new ArrayList<>(List.of(new Entry(0, "")));  // log[0] is a dummy

    // Volatile state: lost in a crash.
    boolean up = true;
    Role role = Role.FOLLOWER;
    int commitIndex = 0, lastApplied = 0;
    StateMachine stateMachine;
    final Map<Integer, String> results = new HashMap<>();   // index -> what apply returned
    int[] nextIndex, matchIndex;                            // leader only
    private final Set<Integer> votes = new HashSet<>();
    private long electionDeadline;
    private long alarmAt = Long.MAX_VALUE;                  // when the pending alarm rings
    private int alarmId;
    private boolean[] inFlight;                             // leader: an AppendEntries awaits a reply
    private int incarnation;                                // bumped by crash: stops heartbeats

    Node(int id, int n, Sim sim, Network net, Observer observer, Supplier<StateMachine> sm) {
        this.id = id;
        this.n = n;
        this.sim = sim;
        this.net = net;
        this.observer = observer;
        this.newStateMachine = sm;
        this.stateMachine = sm.get();
    }

    int lastIndex() {
        return log.size() - 1;
    }

    int lastTerm() {
        return log.get(lastIndex()).term();
    }

    // ---- life cycle -------------------------------------------------------

    void start() {
        resetElectionTimer();
    }

    void crash() {
        up = false;
        incarnation++;                           // stops the heartbeat loop
        alarmId++;                               // and the election alarm
        alarmAt = Long.MAX_VALUE;
    }

    void restart() {
        if (up) return;
        up = true;
        role = Role.FOLLOWER;
        commitIndex = 0;                         // relearned from the leader
        lastApplied = 0;                         // the state machine is rebuilt from the log
        stateMachine = newStateMachine.get();
        results.clear();
        votes.clear();
        if (Bugs.FORGET_VOTE_ON_RESTART) votedFor = -1;
        resetElectionTimer();
    }

    void receive(int from, Message m) {
        if (!up) return;                         // a crashed node hears nothing
        switch (m) {
            case RequestVote rv -> onRequestVote(from, rv);
            case Vote v -> onVote(from, v);
            case AppendEntries ae -> onAppendEntries(from, ae);
            case AppendReply ar -> onAppendReply(from, ar);
        }
    }


    // ... elections, replication and commit: the next three articles
}
```

The split between persistent and volatile state is how we model a disk. `crash()` doesn't touch `currentTerm`, `votedFor` or `log`, and `restart()` only resets the volatile fields: it's as if the node lost power and came back with its disk intact. (A disk that loses data is a different fault; [persistence and snapshots](info:persistence-snapshots) adds it.)

`log[0]` is a dummy entry with term 0, so that real entries start at index 1 like in the paper, and "the entry before the first one" always exists. Forgetting it is the classic off-by-one in Raft implementations.

`incarnation` solves a simulation-specific problem: events scheduled before a crash, like the leader's next heartbeat, are still in the queue after it. Each such event remembers the incarnation it was created in and does nothing if the node has crashed since.

## The cluster

```java
import java.util.function.Consumer;
import java.util.function.Supplier;

/** n nodes, one simulated network, one observer, one seed. */
final class Cluster {
    enum Outcome { OK, NOT_COMMITTED, UNKNOWN }

    record Result(Outcome outcome, String value) {}

    final Sim sim;
    final Network net;
    final Observer observer = new Observer();
    final Node[] nodes;

    Cluster(int n, long seed) {
        this(n, seed, CommandList::new);
    }

    Cluster(int n, long seed, Supplier<StateMachine> stateMachine) {
        sim = new Sim(seed);
        net = new Network(sim, n);
        nodes = new Node[n];
        for (int i = 0; i < n; i++) nodes[i] = new Node(i, n, sim, net, observer, stateMachine);
        net.attach(nodes);
        for (Node node : nodes) node.start();
    }

    /** The running leader with the highest term, or null. */
    Node leader() {
        Node best = null;
        for (Node node : nodes) {
            if (node.up && node.role == Role.LEADER && (best == null || node.currentTerm > best.currentTerm)) {
                best = node;
            }
        }
        return best;
    }

    boolean waitForLeader(long timeoutMs) {
        return sim.runUntil(() -> leader() != null, timeoutMs);
    }

    int highestTerm() {
        int max = 0;
        for (Node node : nodes) max = Math.max(max, node.currentTerm);
        return max;
    }

    /** Submits a command to the leader and calls done exactly once with the outcome. */
    void submit(String cmd, long timeoutMs, Consumer<Result> done) {
        trySubmit(cmd, sim.now() + timeoutMs, done);
    }

    private void trySubmit(String cmd, long deadline, Consumer<Result> done) {
        Node leader = leader();
        if (leader == null) {
            if (sim.now() >= deadline) done.accept(new Result(Outcome.NOT_COMMITTED, null));   // never sent
            else sim.after(5, () -> trySubmit(cmd, deadline, done));
            return;
        }
        int index = leader.propose(cmd);
        poll(leader, index, leader.currentTerm, deadline, done);
    }

    private void poll(Node leader, int index, int term, long deadline, Consumer<Result> done) {
        int status = leader.status(index, term);
        if (status == 1) done.accept(new Result(Outcome.OK, leader.results.get(index)));
        else if (status == -1) done.accept(new Result(Outcome.NOT_COMMITTED, null));
        else if (sim.now() >= deadline) done.accept(new Result(Outcome.UNKNOWN, null));
        else sim.after(1, () -> poll(leader, index, term, deadline, done));
    }

    /** For sequential tests: submit and run the simulation until the outcome is known. */
    Result submitAndWait(String cmd, long timeoutMs) {
        Result[] out = new Result[1];
        submit(cmd, timeoutMs, r -> out[0] = r);
        sim.runUntil(() -> out[0] != null, timeoutMs + 10);
        return out[0];
    }
}
```

`leader()` cheats by looking at every node; a real client would try any node and be redirected. That's fine for testing the algorithm.

`submit` encodes the most important rule of the whole harness. A client learns one of three outcomes:

- `OK`: the command was committed and applied. It must never be lost.
- `NOT_COMMITTED`: we know for sure it wasn't, either because there was never a leader to send it to, or because our entry was replaced by a different one (`status` returns -1; the next articles explain why that proves it was never committed).
- `UNKNOWN`: the deadline passed. The command may or may not have been committed. The harness must **never** treat this as "failed". It checks only that acknowledged writes survive.

`propose` and `status` are node methods written in [log replication](info:log-replication).

## Testing the harness

Before trusting a harness, prove that it can fail. `HarnessTests` feeds the observer violations on purpose, crashes a node, and partitions the network:

```java
import java.util.List;

/** Tests for the harness itself: before trusting it, prove it can fail. */
public class HarnessTests {
    public static void main(String[] args) {
        // 1. The observer must report violations when fed them on purpose.
        Observer obs = new Observer();
        obs.leader(3, 1);
        obs.leader(3, 2);                                   // two leaders in term 3
        obs.applied(0, 7, new Entry(3, "set a 1"));
        obs.applied(1, 7, new Entry(3, "set a 2"));         // two commands at index 7
        obs.applied(2, 7, new Entry(3, "set a 3"));         // and a third
        System.out.println("violations: " + obs.violations.size());
        obs.violations.forEach(v -> System.out.println("  " + v));

        // 2. A crashed node hears nothing and keeps its persistent state.
        Cluster c = new Cluster(5, 1);
        Node node = c.nodes[2];
        node.currentTerm = 4;
        node.votedFor = 1;
        node.log.add(new Entry(4, "set color blue"));
        node.crash();
        node.receive(1, new RequestVote(9, 1, 5, 9));
        System.out.println("after crash: term=" + node.currentTerm + " votedFor=" + node.votedFor);
        node.restart();
        System.out.println("after restart: term=" + node.currentTerm + " votedFor=" + node.votedFor
                + " log=" + node.log.subList(1, node.log.size()) + " commitIndex=" + node.commitIndex);

        // 3. Partitions block exactly the links between groups.
        c.net.partition(new int[]{0, 1}, new int[]{2, 3, 4});
        System.out.println("0->3 blocked: " + c.net.isBlocked(0, 3) + ", 3->4 blocked: " + c.net.isBlocked(3, 4));
        c.net.heal();
        System.out.println("after heal, 0->3 blocked: " + c.net.isBlocked(0, 3));
    }
}
```

```
violations: 3
  ELECTION SAFETY: term 3 has two leaders (1 and 2)
  STATE MACHINE SAFETY: index 7 applied as '3/set a 1' and '3/set a 2'
  STATE MACHINE SAFETY: index 7 applied as '3/set a 1' and '3/set a 3'
after crash: term=4 votedFor=1
after restart: term=4 votedFor=1 log=[Entry[term=4, cmd=set color blue]] commitIndex=0
0->3 blocked: true, 3->4 blocked: false
after heal, 0->3 blocked: false
```

Three violations, each compared against the first value seen. The crashed node ignored a vote request, and after the restart it kept its term, vote and log, and forgot its commit index.

## Summary

- A deterministic, single-threaded, discrete-event simulation runs the whole cluster in virtual time: same seed, same run; fast; no locks.
- Messages are one-way records; replies are separate messages, so late, lost and duplicated replies come for free.
- The network adds delay, loss, duplication and partitions, and checks links both at send and at delivery.
- The observer sees every node and checks election safety and state machine safety, keeping the first value as the truth.
- Crashes keep `currentTerm`, `votedFor` and the log, and reset everything else.
- Clients get `OK`, `NOT_COMMITTED` or `UNKNOWN`, and the harness treats `UNKNOWN` as unknown.
