importance: 4

---

# Prove the guarantees

Using the schema and the `send` method from the article (PostgreSQL 18, JDBC driver `org.postgresql:postgresql:42.7.15`), write a test that:

- starts 8 senders on virtual threads, all in conversation 1;
- has each sender send 100 messages, and send every message a **second time** with the same `client_msg_id`, as a client that timed out would;
- asserts that each retry returns the same `seq` as the first attempt;
- finally checks that there are exactly 800 rows, numbered 1 to 800.

Then remove the `FOR UPDATE` from the `send` method and run it again. What happens, and why?
