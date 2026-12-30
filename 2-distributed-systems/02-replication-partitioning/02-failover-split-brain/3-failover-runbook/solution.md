1. **Confirm the primary is really gone**, not just slow or unreachable from one place: check from two vantage points (the app servers and a bastion host), and check the cloud console for the instance's state. A false failure detection is how split brain starts.
2. **Decide whether to fail over.** If the primary is likely to return within the error budget (say, a host reboot), waiting may be better than losing writes.
3. **Fence the old primary** before promoting anything: stop the instance (or detach its disk, or remove it from the network or security group) so it can't accept writes even if it wakes up. Confirm it's down.
4. **Record the replica's position**: `SELECT pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn(), now()`. If the old primary's disk is still readable later, compare against its last LSN to know exactly which writes were lost.
5. **Promote the replica**: `SELECT pg_promote();` and verify `pg_is_in_recovery()` returns `false` and a test write succeeds.
6. **Redirect clients**: update the DNS name or connection-string configuration the apps use, and restart or recycle connection pools so no connection still points at the old address.
7. **Check the application**: error rates back to normal, writes succeeding.
8. **Deal with the lost window**: note the time of the last replayed transaction (`pg_last_xact_replay_timestamp()`), tell the owners of payment and order data, and reconcile against external records (payment provider, emails sent) for that window.
9. **Rebuild redundancy**: create a new replica from the new primary (or `pg_rewind` the old one into a replica). Until then you're running without a spare.
10. **Write it up** for the incident review, including how long each step took.
