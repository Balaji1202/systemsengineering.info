# Managed services and cost

Every team makes build-or-buy decisions: write it yourself or use a library, run it yourself or pay for a service. In infrastructure the numbers are bigger. Should you run Postgres yourself on virtual machines, or pay a cloud provider for a managed database that handles backups, patching and failover?

A good answer weighs **reliability, people's time and money** together. Money is a legitimate design constraint, not a distraction from "real" engineering: a design the company can't afford is a design that won't ship, or won't survive its first budget review.

## What a managed service does for you

A managed database, queue, cache, search service or Kubernetes control plane takes over:

- **Provisioning, patching and version upgrades.**
- **Backups and point-in-time recovery**, tested by someone who restores them every day.
- **High availability and failover**: the [replication](info:replication) and [failover](info:failover-split-brain) machinery, operated by people who have done it thousands of times.
- **Monitoring, basic hardening, and scaling options.**

What you give up:

- **A premium** over the raw machines underneath.
- **Control**: some settings, extensions and versions aren't available, and some limits (maximum connections, storage types) are fixed.
- **Portability**: provider-specific features create **lock-in**.

What you get back is **time and risk**. The most common causes of self-run database disasters (a backup nobody ever restored, a botched major-version upgrade, a failover that didn't fail over) are exactly what a managed service has practiced at scale.

## Build versus buy: six questions

Ask them in this order:

1. **Is it a differentiator?** If running this component isn't what makes your product special, lean towards buying.
2. **Who operates it?** Who's on call for it at 3 a.m., and do they have the skills? Databases and Kafka clusters are expensive to run *well*.
3. **What happens when it fails?** The more critical the data, the stronger the case for a team that has run it a million times.
4. **What does it cost, all in**, including engineers' time?
5. **How locked in would you be, and what's the exit?** Standard Postgres on a managed service has an easy exit: dump and restore anywhere. A proprietary database doesn't.
6. **Do compliance and data residency allow it?**

A common, sensible default: **buy the undifferentiated heavy lifting** (databases, queues, load balancers, object storage, monitoring), **build what makes your product different**, and prefer managed services that speak **open protocols** (Postgres, the Kafka protocol, the Redis protocol) to keep the exit open.

## Estimating the cost of a design

Every design review should include a rough monthly cost, the same way [the RFC](info:capstone-rfc) included a capacity estimate. The method is a table: for each cost driver, **quantity × unit price**. The lines people forget are data transfer, NAT processing, and logs and metrics.

Here is the scheduler in production at moderate scale, on AWS. **The prices are illustrative round numbers, chosen to show the method, not a quote.** Real prices vary by region, change over time, and come from the provider's pricing pages and calculator:

| Item | Quantity | Unit price (illustrative) | Monthly |
|---|---|---|---|
| Compute for API and workers (4 vCPU, 16 GB) | 3 instances | 120 each | 360 |
| Managed Postgres, highly available (4 vCPU, 16 GB, 500 GB) | 1 | 650 | 650 |
| Managed Redis, small, highly available | 1 | 100 | 100 |
| Load balancer | 1 | 25 | 25 |
| Object storage (exports, backups) | 1 TB | 25 per TB | 25 |
| Data transfer out to the internet | 2 TB | 90 per TB | 180 |
| Cross-zone traffic | 5 TB | 20 per TB | 100 |
| NAT gateway (hourly plus data processed) | 1 gateway, 3 TB | 45 + 50 per TB | 195 |
| Logs and metrics storage | 300 GB | 0.50 per GB | 150 |
| **Total** | | | **about 1,785** |

Read it for **where the money goes**. The database is the biggest single line, which is normal. But data transfer, NAT and observability add up to 625, more than a third of the total, and **none of it is compute**. That pattern is common, and it's why cost reviews often find their savings in traffic patterns and retention settings rather than in instance sizes. [The network article](info:vpcs) showed where that traffic comes from.

```warn header="Look up real prices"
Cloud prices differ between regions, between instance generations, and over time, and they have many small components (per hour, per GB stored, per GB transferred, per request). Never reuse numbers from an article, including this one. Use the provider's pricing calculator, and write the date and region next to your estimate.
```

## The levers

- **Right-size.** Look at real utilization on your dashboards ([Observability](info:observability-red)). Many services run at 10% CPU on instances sized for a peak that never comes.
- **Scale down when idle.** Nights and weekends, if the load allows.
- **Commit to the baseline.** Reserved instances, savings plans and committed-use discounts trade a one- to three-year commitment for a large discount. Commit only to capacity you're sure to keep running.
- **Use spot capacity for interruptible work.** Spot (AWS) or preemptible/spot VMs (Google Cloud, Azure) are spare capacity at a deep discount that the provider can reclaim at short notice. The scheduler's workers are a perfect fit: if an instance disappears, its [leases expire](info:workers-leases) and another worker retries the jobs, which are idempotent. The API and the database are a bad fit.
- **Tier and expire storage.** Lifecycle rules move old objects to cheaper storage classes and delete what nobody needs: old exports, old snapshots, debug logs.
- **Move less data.** Keep chatty components in one zone where availability allows, use VPC endpoints instead of NAT for cloud services, compress, cache at the edge.
- **Cut observability waste.** Sample traces, drop debug logs in production, avoid high-cardinality metrics.
- **Delete what's unused.** Forgotten test environments, unattached disks, idle load balancers, old snapshots.

## Making cost visible

- **Tag every resource** with its team, service and environment, so the bill can be broken down. In Terraform, the AWS provider can apply tags to everything it creates:

  ```hcl
  provider "aws" {
    region = var.region

    default_tags {
      tags = {
        service     = "scheduler"
        team        = "platform"
        environment = var.env
      }
    }
  }
  ```

- **Budgets and alerts** on spend, per team, with anomaly detection. A runaway loop that writes logs can cost thousands overnight, and you want to hear about it in hours, not at the end of the month.
- **Cost in pull requests.** Tools such as Infracost read a Terraform plan and comment "this change adds about 380 a month", so the reviewer sees cost next to the diff.
- **Unit economics.** "We spend 1,785 a month" is hard to act on. At 50 million jobs a month, that's 1,785 / 50,000 ≈ 0.036 per 1,000 jobs, a number that can be compared with what a job earns, tracked as traffic grows, and used to decide whether an optimization is worth an engineer's week. For AI features, the model calls usually dominate this number; aiengineering.info's [cost](https://balaji1202.github.io/aiengineering.info/cost.html) article covers that side.
- **Review monthly**, with the people who can change the architecture.

## Cost and reliability trade off

More zones, more replicas and longer retention all cost more. Make the trade-off explicitly, using your reliability targets ([SLOs](info:slos)): don't pay for 99.99% availability if the business needs 99.9%, and don't save money by removing what lets you recover. Tested backups are never the place to economize.

## What goes wrong

- **No cost estimate in the design**, then a surprising bill.
- **Unbounded autoscaling** plus a bug that scales to the maximum.
- **Data transfer and NAT charges** nobody estimated.
- **Forgotten resources** that accumulate for years.
- **Over-committing** to a discount plan for a service that's later shut down.
- **Choosing the cheapest option with nobody to operate it.**
- **Self-managing a critical database "because managed is expensive"** without counting the engineers' time it takes.

## Summary

- Managed services trade a price premium and some control for operations, tested backups and failover done by specialists.
- Build what differentiates you; buy the heavy, undifferentiated parts, preferably on open protocols.
- Estimate cost in every design: quantity × unit price per driver, including data transfer, NAT and observability.
- Savings often hide in traffic and retention, not compute. Spot capacity suits interruptible, idempotent work like the scheduler's workers.
- Tag everything, set budget alerts, show cost in pull requests, and track unit costs.
