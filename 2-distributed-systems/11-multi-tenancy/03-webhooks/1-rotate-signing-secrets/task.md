importance: 4

---

# Rotate a signing secret without downtime

A customer suspects their webhook signing secret leaked and wants a new one. If you, the sender, switch to the new secret at once, every delivery fails verification until they deploy the new secret, and if they deploy first, the same happens the other way round.

Design a rotation that never fails a valid delivery:

- The `webhook-signature` header may contain several space-separated signatures.
- Write `signAll` for the sender (one signature per active secret) and `verify` for the receiver (accept if any signature matches any secret the receiver holds).
- Walk through the steps of a rotation and show that each step verifies.
