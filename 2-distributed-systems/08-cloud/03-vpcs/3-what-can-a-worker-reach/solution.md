The worker runs in an app subnet with the `app` security group, so the attacker can:

- connect to **Postgres on 5432**, with whatever credentials the worker has: read and modify every job, and any other data that database user can touch;
- connect to **any host on the internet on port 443** through the NAT gateway: exfiltrate data, download tools, talk to a command-and-control server;
- reach other instances in the `app` group only if a rule allows it (none does here), and nothing in the data tier except Postgres.

They can't accept inbound connections from the internet, or reach anything on ports other than 5432 and 443.

Changes:

1. **Restrict egress to known destinations**: route outbound traffic through a proxy that only allows the hosts the handlers need, or allow-list their addresses. Cost: someone must maintain the list, and a new integration needs a change first. [Egress control](info:egress-control) covers the options.
2. **Least privilege in the database**: give the worker its own Postgres role that can only `SELECT` and `UPDATE` the `jobs` table and `INSERT` into `runs`, separate from the API's role and from any admin role. Cost: more roles and grants to manage, and migrations need care.

Others worth naming: run the API and the workers in separate security groups so a compromised worker can't pose as the API; and keep secrets per service, so one breach doesn't expose all of them.
