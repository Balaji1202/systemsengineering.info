importance: 5

---

# Revoke access, out of order

Create the `documents` and `chunks` tables from the article in your own database and add three documents: a travel policy readable by `group:all-staff`, a Q3 board deck readable by `group:board` and `user:cfo`, and a finance travel budget readable by `group:finance` (ACL version 2).

1. Write the permission-filtered keyword query and run it for a finance analyst (`user:raj`, `group:all-staff`, `group:finance`) with the query "travel".
2. The source sends two events for the budget document: version 3 removes `group:finance` (leaving only `user:cfo`), and a delayed copy of version 2 arrives afterward. Write the ACL worker's update so the final state is correct whatever the order.
3. Run the query for Raj again.
