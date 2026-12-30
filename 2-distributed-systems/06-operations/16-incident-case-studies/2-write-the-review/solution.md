**Summary.** From about 09:12 to 10:10 on <date>, roughly a third of order-history page loads failed with "something went wrong". The 09:12 release read a new column, `orders.notes`, from the read replica, which was 40 minutes behind the primary and didn't have the column yet. Rolling back stopped the errors at 10:10. No data was lost.

**Timeline.**

| Time | Event |
|---|---|
| (before 09:12) | A large reporting query starts on the read replica; replication lag grows to about 40 minutes |
| 09:12 | Release 7c1e deployed; its migration adds `orders.notes` on the primary |
| ~09:12 | Order-history reads routed to the replica start failing (`column "notes" does not exist`) |
| 09:40 | Support reports customer errors (first detection, 28 minutes after impact began) |
| 09:55 | Engineer finds the error in the logs |
| 10:02 | Replica lag of 40 minutes identified |
| 10:10 | Release rolled back; errors stop |
| 10:30 | Reporting query stopped; lag back to 0 at 10:52 |
| 11:05 | 7c1e redeployed successfully |

**Trigger.** Release 7c1e started reading `orders.notes` while the read replica didn't have that column yet.

**Contributing causes.**

1. The release read a new column in the same release that created it. Under expand and contract ([Deployment strategies](info:deployment-strategies)), reading would have come in a later release, after the column existed everywhere.
2. Replicas apply schema changes through replication, so a lagging replica lacks new columns. Nothing in the deploy process checked replica lag.
3. A reporting query ran on the replica that serves user traffic, and could hold back replication for 40 minutes.
4. No alert fired: there was no SLO alert on order-history errors, and no alert on replication lag. A customer noticed first.

**What went well.** The rollback was quick and fully effective once the cause was suspected. The redeploy after the lag cleared went smoothly.

**What went poorly.** Detection took 28 minutes and came from support. Twenty minutes passed between the first page from support and the rollback; with "roll back first" as the runbook's default for errors after a deploy, it could have been minutes.

**Actions.**

| Action | Owner | Due |
|---|---|---|
| Add availability SLO and burn-rate alert for order-history | orders team | <date> |
| Alert when replica lag exceeds 30 s for 5 minutes | platform team | <date> |
| Deploy pipeline checks replica lag before running migrations, and waits | platform team | <date> |
| Move reporting queries to a separate replica | data team | <date> |
| Review checklist: new columns are read only in a later release | orders team | <date> |
| Runbook: errors right after a deploy, roll back first | orders team | <date> |

Notice what the review doesn't say: nobody "forgot" or "should have known". The causes are about the process and the system, so the actions change the process and the system.
