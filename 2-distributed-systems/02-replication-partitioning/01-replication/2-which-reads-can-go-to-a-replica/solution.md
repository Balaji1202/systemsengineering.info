1. **Fine.** Product data changes rarely, and a listing that's a second old harms nobody.
2. **Not fine.** It's a read-your-writes read. A lagging replica says "order not found" right after the customer paid: the most alarming possible moment. Read it from the primary, or use one of the techniques in [read consistency](info:read-consistency).
3. **Fine.** A day-old order has long since replicated. (Unless the user also just cancelled one, which is the same read-your-writes problem.)
4. **Fine for display, not for the decision.** Showing a button based on slightly stale stock is acceptable; the actual reservation must happen on the primary, inside the checkout transaction, or you'll oversell.
5. **Fine, and better than the primary.** It's an analytic query; a replica (or a warehouse) keeps it off the primary ([OLTP and OLAP](info:oltp-olap)). Being a second behind doesn't matter for this number.
