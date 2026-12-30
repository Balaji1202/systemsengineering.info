- **CPU above 80 percent: delete it** (keep the graph). It never led to an action. High CPU isn't a user symptom; if it hurts users, the latency or error SLO alert fires.
- **Error budget fast burn: keep as a page.** It fired once, for a real problem, and led to the right action.
- **A pod restarted: delete it or replace it.** Single restarts are routine (node maintenance, a rare crash). Replace it with a ticket-level alert on *repeated* restarts, such as more than 3 in 15 minutes for the same Deployment, which signals a crash loop or OOM kills.
- **Disk 85 percent full: demote to a ticket**, and add a page on a projection instead: "disk will be full within 4 hours at the current growth rate". 85 percent with slow growth can wait until morning; fast growth can't.
- **Jobs not draining: keep as a page, and automate the fix.** It reflects user impact (delayed confirmations), and twice the action was "scale the workers": that's toil, so add autoscaling on queue age. Then the page only fires when autoscaling isn't enough.
- **Certificate expires in 14 days: demote to a ticket**, and better, automate renewal ([Certificate rotation](info:cert-rotation)). Fourteen days' warning is never a 3 a.m. emergency.

After the changes, last week would have produced about 4 pages instead of 23, each for something that needed a human then.
