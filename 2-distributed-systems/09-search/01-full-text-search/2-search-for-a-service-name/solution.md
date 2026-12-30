The search box split the identifier into two words, and the English stemmer made them match more than they should:

- Line 1 contains `order` and `service` as parts of the hyphenated word.
- Line 2: "orders" stems to `order`, and "service" to `servic`.
- Line 3: "ordering-service" is split into `ordering-servic`, `order`, and `servic`, because "ordering" stems to `order`.
- Line 4: "servicing" stems to `servic`, and "order" is there too, in a different place. `&` doesn't care about position.

Keep the hyphenated identifier as one token. Both configurations recognize it, and `plainto_tsquery` turns it into a phrase:

```sql
SELECT to_tsquery('english', 'order-service'), to_tsquery('simple', 'order-service');
```

```
               to_tsquery                |                to_tsquery
-----------------------------------------+-------------------------------------------
 'order-servic' <-> 'order' <-> 'servic' | 'order-service' <-> 'order' <-> 'service'
```

The first lexeme is the whole identifier, and `<->` requires the parts to follow each other. Searching the unstemmed column gives exactly one line:

```sql
SELECT id, line FROM logs WHERE tokens @@ plainto_tsquery('simple', 'order-service');
```

```
 id |                   line
----+------------------------------------------
  1 | order-service timed out calling payments
(1 row)
```

The stemmed column with `plainto_tsquery('english', 'order-service')` also returns only line 1 here, but the `simple` column is the safer choice for identifiers: what is stored is exactly what people type, which matters for highlighting, autocomplete, and synonym lists. The usual design searches both columns: `words` for prose questions and `tokens` for anything that looks like an identifier.
