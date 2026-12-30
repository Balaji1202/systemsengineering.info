```sql
CREATE TABLE reviews (
    customer_id bigint      NOT NULL REFERENCES customers (id),
    product_id  bigint      NOT NULL REFERENCES products (id),
    rating      smallint    NOT NULL CHECK (rating BETWEEN 1 AND 5),
    body        text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (customer_id, product_id)
);
```

The composite primary key `(customer_id, product_id)` enforces "at most one review per customer per product". `body` is the only nullable column, because a rating without text is a real, meaningful state. `DEFAULT now()` fills in the time when the insert doesn't.

A valid review, then one insert per rule:

```sql
INSERT INTO reviews (customer_id, product_id, rating, body)
VALUES (1, 1, 5, 'Sturdy, and the oak is lovely.');

INSERT INTO reviews (customer_id, product_id, rating) VALUES (1, 1, 4);
INSERT INTO reviews (customer_id, product_id, rating) VALUES (2, 4, 6);
INSERT INTO reviews (customer_id, product_id, rating) VALUES (2, 99, 4);
```

```
INSERT 0 1
ERROR:  duplicate key value violates unique constraint "reviews_pkey"
DETAIL:  Key (customer_id, product_id)=(1, 1) already exists.
ERROR:  new row for relation "reviews" violates check constraint "reviews_rating_check"
DETAIL:  Failing row contains (2, 4, 6, null, 2026-12-30 04:11:51.438545+00).
ERROR:  insert or update on table "reviews" violates foreign key constraint "reviews_product_id_fkey"
DETAIL:  Key (product_id)=(99) is not present in table "products".
```

(The timestamp in the second error is whenever you ran it.)

```sql
DROP TABLE reviews;
```

A surrogate `id` primary key plus `UNIQUE (customer_id, product_id)` would also be correct, and is handy if other tables will refer to reviews (for example, "helpful" votes). Some designs also require that the customer actually bought the product. That's a rule across tables, which a `CHECK` can't express: enforce it in the code that inserts reviews, inside the same transaction as the check.
