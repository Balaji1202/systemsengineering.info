# Incidents, runbooks and on-call

At 9:02 a.m. checkout errors jump from 0.1 to 8 percent. Someone has to notice, find the cause, stop the damage, and tell people what's going on, while customers are affected the whole time. The engineers who handle incidents well aren't smarter than anyone else. They follow a practiced routine, they communicate clearly, and they rely on documents written in advance for exactly this moment.

The previous articles built the alarms: probes, metrics and [SLO burn-rate alerts](info:slos). This one is about what happens when an alarm goes off: how an incident runs, what to do in the first minutes, and how to write the **runbook** that a tired engineer will follow at 3 a.m.

## The shape of an incident

Almost every incident goes through the same stages:

1. **Detect.** An alert fires, or a customer reports a problem. The time from the problem starting to someone knowing about it is the first number worth improving. When customers notice before your monitoring does, that's a finding in itself.
2. **Triage.** How bad is it, how many users, which service? Assign a **severity**. A common scale: SEV1, a full outage or data loss; SEV2, major degradation for many users; SEV3, minor or limited impact.
3. **Mitigate.** Make the user impact stop, by the fastest safe means.
4. **Diagnose.** Find the cause, now that the pressure is off.
5. **Resolve and verify.** Confirm the metrics are back to normal and stay there.
6. **Learn.** Write a blameless review ([Incident case studies](info:incident-case-studies) shows the format).

The order of 3 and 4 is the most important habit in operations.

### Mitigate before you diagnose

Users are suffering while you investigate. Often you can stop the suffering without knowing the cause:

- **Roll back** the last deploy, if it was recent. A rollback that takes two minutes beats an hour of debugging, even if the deploy turns out to be innocent.
- **Turn off a feature flag** for the new feature.
- **Fail over** to a replica or another region.
- **Shed load**: rate-limit, or turn off expensive non-essential features.
- **Add capacity**: scale up, if the problem is load.

Then diagnose calmly, with logs and metrics preserved. "What changed recently?" is the most productive first question: most incidents follow a deploy, a configuration change, a traffic change or a dependency's change.

```warn header="One change at a time"
Under pressure it's tempting to change several things at once: restart the pods, bump the memory limit and roll back. If the problem goes away, you won't know which change fixed it, and if it gets worse, you won't know which change hurt. Make one change, watch its effect, write it down, then decide the next.
```

### Roles

In a small incident, one person does everything. In a larger one, separate the roles so that nobody tries to debug and coordinate at the same time:

- The **incident commander** coordinates, makes decisions and keeps everyone focused. They deliberately don't debug, so that someone keeps the overall picture.
- **Responders** investigate and change things, telling the commander what they do before they do it.
- A **communications lead** updates stakeholders and customers on a fixed schedule ("next update in 30 minutes"), even when there's no news.
- A **scribe** records the timeline as it happens: times, observations, actions, decisions.

Even when you're alone, knowing the roles helps you ask the right questions: who's deciding? Who's been told? Who's writing this down?

### Describe impact precisely

"The API is slow" is not useful. "p99 latency of `POST /orders` went from 200 ms to 2 s for about 30 percent of requests since 14:05; checkout success is down 8 percent" tells everyone how bad it is, where to look and when it started. Learn the normal values of your service's key signals (request rate, error ratio, p99 latency, saturation) in quiet times. **Knowing normal is what lets you see abnormal in seconds.**

## What a runbook is for

A **runbook** answers, for one specific alert or failure: *what is happening, how bad is it, what do I do first, and whom do I call?* It isn't an essay on the system's design. It's a checklist for the worst possible reader: tired, stressed, possibly new to the team, and needing to act within minutes.

Every alert that can wake someone up should link to one. An alert without a runbook forces improvisation under the worst conditions.

## The structure that works

Here's a runbook for an alert on the orders service's job queue (the queue and workers from [Workers and leases](info:workers-leases)):

```text
RUNBOOK: Order jobs are not draining (oldest ready job older than 60 s)
Owner: orders team · Last tested: 2026-11-18

SYMPTOM   Alert "OrderJobsNotDraining" fired. Jobs wait more than 60 s before a worker starts them.
IMPACT    Order confirmations and receipts are delayed. No data is lost.
          Severity SEV3; SEV2 if it lasts more than 15 minutes.

FIRST     1. Dashboard "Orders / Queue": is jobs_ready growing, or flat and high?
          2. kubectl -n orders get pods -l app=orders-worker
             Are the workers Running and 1/1 ready? Restart counts rising?
          3. kubectl -n orders logs -l app=orders-worker --tail=50
             Repeated errors?

DECIDE    Workers missing or crash-looping       -> runbook "Orders workers crash-looping"
          Workers healthy, queue growing,
            job duration normal                  -> not enough capacity: SCALE
          Many jobs failing the same way,
            started after a deploy               -> bad release: ROLL BACK

SCALE     kubectl -n orders scale deployment/orders-worker --replicas=<current x 2>
          Maximum 20 replicas: the database allows 200 connections, 10 per worker.
          Then update replicas in the deploy repository, or the next deploy undoes it.

ROLL BACK kubectl -n orders rollout undo deployment/orders-worker

VERIFY    jobs_ready falling, and oldest ready job younger than 10 s, for 5 minutes.

ESCALATE  No improvement after 15 minutes: page the database on-call.
          Do not restart the database.

NOTES     Workers hold leases of 30 s. Jobs held by a killed worker are retried
          automatically after the lease expires, so killing workers loses no jobs.
```

The principles behind it:

- **The first action comes first.** Symptom and impact in two lines, then what to do. No scrolling past background.
- **Commands are copy-pasteable**, with the namespace and labels filled in.
- **Decisions are explicit**: if this, do that.
- **Limits are stated**: the maximum replicas and why; what not to touch.
- **"Fixed" is defined**, so nobody declares victory when a graph wiggles.
- **Escalation is normal.** The runbook says when and whom, so calling for help is following the procedure, not admitting failure.
- **It's dated and owned.** Commands go stale when deployments are renamed and dashboards move. A stale runbook is worse than none, because it's trusted.

## Test a runbook by using it

The only reliable test is to follow the runbook, exactly as written, while the failure is really happening, in a safe environment. Cause it (scale the workers to zero on a test cluster, break a database URL), hand the runbook to a colleague who didn't write it, and watch where they hesitate. Every question they ask is a missing line. It's user testing, with the runbook as the UI.

Update the runbook after every real incident it was used in. A runbook that incidents never change is probably not being used.

## Good alerts, good on-call

- **Page only for things that need a human now**: user-visible symptoms and fast budget burn. Everything else goes to a ticket queue for working hours.
- **Every alert needs an owner, a severity and a runbook link.**
- **Few pages, for real reasons.** A rule of thumb from SRE practice: if on-call engineers are paged more than a couple of times per shift, there's too much noise.
- **Hand over** at the end of every shift: what happened, what's still open, what to watch, whom to call.
- **Review the alerts regularly.** For each alert that fired: did someone take an action because of it? If not, change its threshold, merge it with another, demote it to a ticket, or delete it.

```warn header="Alert fatigue is a safety problem"
People who receive dozens of meaningless alerts learn to ignore alerts, and then they miss the real one. Treat every noisy alert as a bug, with the same priority as a bug in the product.
```

## Turn runbooks into automation

If a runbook step is the same every time ("scale the workers to twice the current count"), it's **toil**: manual, repetitive work with no lasting value. Mature teams turn runbook steps into scripts, then into automation that runs without a human. The worker scaling above is exactly what an autoscaler on queue age does ([Resources, limits and autoscaling](info:resources-autoscaling)). The rollback becomes the automatic rollback of a canary ([Deployment strategies](info:deployment-strategies)).

The runbook doesn't disappear when its steps are automated. It shrinks to the cases the automation can't handle, plus how to tell whether the automation itself has failed.

## Summary

- Incidents go detect, triage, mitigate, diagnose, resolve, learn. Mitigate first: roll back, turn off a flag, fail over, shed load, add capacity.
- Change one thing at a time, describe impact with numbers, and know your service's normal values.
- In larger incidents, separate the incident commander, responders, communications and the scribe.
- A runbook is a checklist for one alert: symptom and impact, first actions, explicit decisions, limits, verification and escalation. Date it and name an owner.
- Test runbooks by having someone else follow them during a real (safe) failure, and update them after every incident.
- Page only for what needs a human now, give every alert an owner, severity and runbook, prune alerts that lead to no action, and automate repeated runbook steps.
