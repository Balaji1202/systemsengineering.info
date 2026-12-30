# Learning from incidents

Other people's outages are the cheapest lessons there are: someone else paid for them, and the best ones have been written up in detail by the companies involved. Reading them is the fastest way to build an instinct for what breaks, and for the safeguards that would have helped.

This article retells five well-known incidents in a few paragraphs each and connects them to what this tutorial covers. The summaries are deliberately short and keep to details that the companies' own public write-ups report; treat specific figures as approximate, and read the originals (search for each company's post-mortem) for the full story. Then it shows how to write your own incident review.

## Cloudflare, July 2019: a regular expression that ate the CPU

**What happened.** Cloudflare deployed a new rule to its web application firewall, the component that inspects HTTP requests for attacks on every edge server. The rule contained a regular expression that, on certain inputs, made the matching engine **backtrack** through an enormous number of possibilities. The rule went to the whole network at once. CPU on edge servers worldwide hit 100 percent and a large share of traffic failed for roughly half an hour, until the firewall rules were disabled globally.

**Why a regex can do that.** Backtracking engines, including Java's `java.util.regex`, try one way to match, and when it fails, back up and try another. Patterns with several `.*` that can each take the same characters have many ways to split the input, and all of them are tried before the engine gives up. Here's the core of the problem, `.*.*=.*`, on inputs that almost match:

```java
import java.util.regex.Pattern;

public class Backtracking {
    public static void main(String[] args) {
        // The core of the 2019 rule: several .* that can split the same text in many ways.
        Pattern rule = Pattern.compile(".*.*=.*;");
        for (int n = 250; n <= 4_000; n *= 2) {
            String input = "x=" + "x".repeat(n);             // no ';', so the match must fail
            long start = System.nanoTime();
            boolean found = rule.matcher(input).find();
            long ms = (System.nanoTime() - start) / 1_000_000;
            System.out.printf("%,7d characters: %-5s %,7d ms%n", input.length(), found, ms);
        }
    }
}
```

A typical run on a laptop:

```
    252 characters: false      23 ms
    502 characters: false      39 ms
  1,002 characters: false     334 ms
  2,002 characters: false   2,366 ms
  4,002 characters: false  18,750 ms
```

Each doubling of the input makes matching about eight times slower: cubic growth. Four kilobytes, an ordinary request size, cost nearly 19 seconds of CPU for one match. In a server that checks every request, a few such requests occupy every core.

**Lessons.**

- **Roll out gradually**, configuration and rules included, with automatic rollback on metrics ([Deployment strategies](info:deployment-strategies)). A rule pushed to 1 percent of servers would have hurt 1 percent.
- **Bound the work any input can cause.** Use regex engines that guarantee linear time (RE2 and its ports), limit input sizes, or run matching with a time budget. This class of bug is called ReDoS, "regular expression denial of service".
- **Have a kill switch, and make it the first thing you reach for.**

## GitLab, January 2017: the wrong server, and backups that didn't work

**What happened.** While fighting a database replication problem under heavy load, late at night, an engineer intended to delete the data directory on the **secondary** database server, to re-seed it from the primary. The command ran on the **primary**. By the time it was stopped, most of the production data was gone. When the team turned to their backups, they found that several mechanisms they had believed in weren't working: some had been failing silently, some weren't configured the way people assumed. They restored from a copy about six hours old, losing six hours of data, and live-streamed the recovery publicly.

**Lessons.**

- **A backup you've never restored is not a backup.** Test restores regularly and automatically, and alert when a backup job fails or produces something suspiciously small.
- **A replica is not a backup.** Replication copies mistakes, deletions included, within milliseconds ([Replication](info:replication)).
- **Make destructive commands hard to run on the wrong machine**: distinct prompts per host, confirmations that require typing the host name, fewer people with that access.
- **Fatigue is a hazard.** Hand over rather than make risky changes at the end of a long night.
- **Transparency builds trust.** GitLab's openness during and after the incident became a model for the industry.

## Amazon S3, February 2017: a typo with a huge blast radius

**What happened.** An engineer investigating a slow billing subsystem of S3 in one AWS region ran an established command to take a small number of servers out of service. One input was entered incorrectly, and a much larger set of servers was removed, including servers supporting two subsystems that the whole regional storage service depended on. Those subsystems had to be fully restarted, which hadn't been done at that scale for years and took far longer than expected. Many websites and services that depended on S3 in that region, including parts of AWS itself, were degraded for around four hours.

**Lessons.**

- **Tools that remove capacity need guardrails**: never below a minimum remaining capacity, never faster than a set rate. AWS reported changing its tool in exactly these ways.
- **Reduce the blast radius** of any single action, and of any single component (split large systems into smaller independent cells).
- **Test recovery from cold.** Tolerating failures isn't the same as recovering from them. A system that takes hours to restart is fragile however redundant it is.
- **Know your hidden dependencies.** Many companies discovered on that day that they depended on one region of one service, sometimes through a vendor.

## GitHub, October 2018: 43 seconds of network trouble, a day of recovery

**What happened.** During routine maintenance, connectivity between GitHub's US East Coast network hub and its primary US East Coast data center was lost for 43 seconds. The automation that managed failover for the MySQL clusters saw the primaries as unreachable and promoted replicas in a West Coast data center. When connectivity returned, **both sides had accepted writes the other didn't have**. Reconciling them without losing users' data, while also coping with the latency of running the application across the country from its new primaries, took about 24 hours of degraded service.

**Lessons.**

- This is split brain, from [Failover and split brain](info:failover-split-brain), in the real world. **Automatic failover can turn a short, self-healing glitch into a long incident.**
- Cross-data-center failover is a trade-off between losing availability and losing data ([CAP and PACELC](info:cap-pacelc)). Decide it deliberately, in advance, per system.
- **Rehearse the case where the "failed" node isn't dead.** Fencing ([Process pauses and fencing](info:process-pauses-fencing)) and clear rules for diverged writes are what make it safe.

## Knight Capital, August 2012: a repurposed flag

**What happened.** A US trading firm deployed new software to the eight servers of its order-routing system, by hand. One server didn't get the new code. The new code used a configuration flag that had **previously meant something else**: on the old code, it activated trading logic that had been unused for years. When the market opened, the server with the old code began sending a flood of unintended orders. It took about 45 minutes to stop, and the firm lost about $440 million by its own estimate at the time (the SEC's later order puts it above $460 million). It survived only by being rescued and acquired.

**Lessons.**

- **Never reuse a flag, field or name for a new meaning** ([API evolution](info:api-evolution) makes the same point about message fields).
- **Automate deployments and verify that every server runs the same version** ([Build once, promote everywhere](info:build-once-promote): make "what is running?" a one-step question).
- **Remove dead code.** Code nobody runs is code nobody has tested recently.
- **Kill switches and fast detection** matter most when an automated process can do damage faster than humans can read a dashboard.

## The patterns

Look across the five and the same causes appear again and again:

- **A change applied everywhere at once** (Cloudflare, Knight Capital).
- **A recovery path that had never been tested**: backups, cold restarts (GitLab, S3).
- **A small human error with a huge blast radius** (GitLab, S3, Knight Capital).
- **Automation acting on incomplete information** (GitHub).
- **Slow detection, or no quick way to stop the damage** (Cloudflare, Knight Capital).
- **Dependencies nobody had mapped** (S3).

None of these was a single person's mistake. In each case, a mistake that will always eventually happen met a system that let it do enormous damage. That's where the fixes belong.

## Writing your own incident review

After an incident, write a review (often called a **post-mortem**) with a fixed structure:

1. **Summary**: what happened, the user impact, and how long it lasted, in a few sentences.
2. **Timeline**: timestamped events from the first sign of trouble, including when it was detected, each action taken, and when impact ended. The scribe's notes ([Incidents, runbooks and on-call](info:runbooks-on-call)) are the raw material.
3. **Trigger**: what started it.
4. **Contributing causes**: the conditions that let the trigger become an incident. There are almost always several.
5. **What went well, and what went poorly.**
6. **Actions**: concrete changes, each with an owner and a date.

Keep it **blameless**. Ask "what about the system made this mistake easy and costly?", not "who did it?". People who fear blame leave out details, and the details are exactly what prevents the next incident. "The engineer ran the command on the wrong host" ends the analysis; "both hosts had identical prompts, the runbook didn't say how to check, and the command didn't ask for confirmation" produces three fixes.

```warn header="Hindsight bias"
Reading an incident afterwards, the right move looks obvious. It wasn't, to the people involved: they had less information, more pressure and no idea how the story ended. A review that says "they should have known" teaches nothing. Ask what they knew at each moment, and why their actions made sense to them then.
```

Finally, turn lessons into **questions you ask in every design review**: "How is this rolled out gradually?", "When did we last restore this backup?", "What stops this tool from removing too much?", "What happens if the old primary isn't dead?". [Design documents](info:design-docs) shows where such questions belong.

## Summary

- Cloudflare 2019: an expensive regex rolled out everywhere at once. Roll out gradually, bound per-input work, and use the kill switch first.
- GitLab 2017: a command on the wrong server and untested backups. Test restores; a replica isn't a backup.
- S3 2017: a mistyped input removed too much capacity, and cold recovery was slow. Add guardrails, reduce blast radius, test recovery.
- GitHub 2018: automatic failover during a 43-second blip caused split brain. Decide cross-site failover deliberately and rehearse it.
- Knight Capital 2012: a reused flag and an incomplete manual deploy. Never reuse names, automate and verify deploys, remove dead code.
- Write blameless reviews with a timeline, several contributing causes and owned actions, and turn the lessons into design-review questions.
