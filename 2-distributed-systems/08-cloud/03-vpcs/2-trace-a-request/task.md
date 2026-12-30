importance: 4

---

# Trace one request

A user's browser sends `POST https://jobs.example.com/jobs`. Trace it through the network in this article, hop by hop, to the database and back. At each hop, name the subnet and the rule (route or security group rule) that lets it through.

Then: a developer wants to connect to the database from their laptop "just for a minute" by adding `5432 from 0.0.0.0/0` to `db`. Why would that rule alone not work, and why is that good news?
