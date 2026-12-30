1. The query, with Raj's principals:

   ```sql
   SELECT d.title
   FROM chunks c
   JOIN documents d ON d.id = c.doc_id,
        websearch_to_tsquery('english', 'travel') q
   WHERE c.tsv @@ q
     AND NOT d.deleted
     AND d.acl && '{user:raj,group:all-staff,group:finance}'::text[];
   ```

   It returns the travel policy and the finance travel budget, but not the board deck, even though the deck mentions travel.

2. Apply an ACL only if it's newer than the one stored:

   ```sql
   UPDATE documents SET acl = '{user:cfo}', acl_version = 3
   WHERE source = 'drive' AND source_id = 'f-902' AND acl_version < 3;

   UPDATE documents SET acl = '{group:finance}', acl_version = 2      -- the late event
   WHERE source = 'drive' AND source_id = 'f-902' AND acl_version < 2;

   SELECT title, acl, acl_version FROM documents WHERE source_id = 'f-902';
   ```

   ```
   UPDATE 1
   UPDATE 0
            title         |    acl     | acl_version
   -----------------------+------------+-------------
    Finance travel budget | {user:cfo} |           3
   ```

   Without the version check, the late event would silently restore finance's access: a revocation undone by a message queue. If the source doesn't provide versions, fetch the current ACL from the source when you process any permission event, instead of trusting the event's payload.

3. Raj now gets only the travel policy. Only one row changed; no chunk was re-embedded. That's why ACLs live on the document, not on each chunk's embedding.
