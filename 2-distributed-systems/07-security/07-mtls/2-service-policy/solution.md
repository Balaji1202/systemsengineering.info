1. The policy, default deny:

   | Caller | Target | Allowed |
   |---|---|---|
   | `billing-service` | orders | `GET /orders/*`, `POST /orders/*/paid` |
   | `notifications` | orders | `GET /orders/*` |
   | `admin-tool` | orders | `DELETE /orders/*` (plus whatever else it needs, audited) |
   | anyone else | anything | nothing |

2. In the target service, after the handshake, from the verified certificate's identity, in the same central `can(caller, action, resource)` check that handles users ([authentication and authorization](info:authn-authz)). A service mesh can enforce it in the proxy instead; it's still worth a check in the service for the operations that matter most. A denied call gets `403`: the caller is authenticated, just not allowed. Log the caller identity with every denial; a sudden stream of them is a signal.

3. Everything identity was for. You can't tell from logs which service did what, you can't write a per-caller policy, and if any one service is compromised its key works as all three, so revoking it breaks all three. One identity per service (and per environment) is what makes least privilege and attribution possible.
