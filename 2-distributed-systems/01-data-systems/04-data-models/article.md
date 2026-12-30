# Data models

Say every order stores a copy of the customer's name. Reading an order is easy, because everything is in one place, but renaming the customer means finding every order that copied the name. Store the customer once, by id, and the rename is one update, but every read has to look the customer up. Both choices have a cost.

Databases face the same trade-off, at a larger scale. A **data model** is how you shape and connect your data, and it decides what's easy, what's hard, and what's slow. This article compares the two most common models on the same data, in the same database, so the differences you see are the model's and not the engine's.

## Relational and document

**Relational.** Data lives in tables of typed rows. Relationships are ids (foreign keys), joined at query time. The database enforces the shape (types, constraints) and can answer questions you didn't plan for, because any tables can be joined. You built schemas like this in [schema design](info:schema-design).

**Document.** Each record is a self-contained JSON document that can embed related data. Everything about one thing is stored together, so a single read returns a whole page's worth. Many document stores check the shape when you *read* rather than when you write (**schema-on-read**). "Schemaless" really means the schema is implicit, enforced (or not) by application code.

Postgres's `jsonb` type lets you use the document model inside a relational database. That makes a fair experiment possible: same engine, same machine, two models.

## The same blog, modeled twice

Create a scratch database (`CREATE DATABASE lab;` in `psql`), connect to it with `\c lab`, and turn on `\timing` so `psql` prints how long each statement takes. Then load a blog with 1,000 authors, 100,000 posts, and 500,000 comments, first as normalized tables:

```sql
CREATE TABLE authors (id int PRIMARY KEY, name text NOT NULL);
CREATE TABLE posts (id int PRIMARY KEY, author_id int NOT NULL REFERENCES authors(id), title text NOT NULL);
CREATE TABLE comments (id serial PRIMARY KEY, post_id int NOT NULL REFERENCES posts(id),
                       author_id int NOT NULL REFERENCES authors(id), body text NOT NULL);
CREATE INDEX ON posts(author_id);
CREATE INDEX ON comments(post_id);
CREATE INDEX ON comments(author_id);

INSERT INTO authors SELECT g, 'Author ' || g FROM generate_series(1, 1000) g;
INSERT INTO posts SELECT g, 1 + (g % 1000), 'Post number ' || g FROM generate_series(1, 100000) g;
INSERT INTO comments (post_id, author_id, body)
SELECT 1 + (g % 100000), 1 + (random() * 999)::int, 'Comment ' || g FROM generate_series(1, 500000) g;
```

Then as one document per post, with the author's name and every comment (with its commenter's name) embedded:

```sql
CREATE TABLE posts_doc (id int PRIMARY KEY, doc jsonb NOT NULL);
INSERT INTO posts_doc
SELECT p.id, jsonb_build_object(
    'title', p.title,
    'author', jsonb_build_object('id', a.id, 'name', a.name),
    'comments', coalesce((SELECT jsonb_agg(jsonb_build_object(
                   'body', c.body,
                   'author', jsonb_build_object('id', ca.id, 'name', ca.name)) ORDER BY c.id)
                FROM comments c JOIN authors ca ON ca.id = c.author_id
                WHERE c.post_id = p.id), '[]'::jsonb))
FROM posts p JOIN authors a ON a.id = p.author_id;
VACUUM ANALYZE;
```

One document looks like this:

```json
{"title": "Post number 42",
 "author": {"id": 43, "name": "Author 43"},
 "comments": [{"body": "Comment 41", "author": {"id": 826, "name": "Author 826"}},
              {"body": "Comment 100041", "author": {"id": 208, "name": "Author 208"}},
              ...]}
```

The sizes came out similar: 61 MB for the tables with their indexes, 67 MB for the documents. Space won't decide this.

## Reading a page

A post page needs the title, the author's name, and every comment with its commenter's name. Relationally, that's four tables:

```sql
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT p.title, a.name AS author, c.body, ca.name AS commenter
FROM posts p
JOIN authors a        ON a.id = p.author_id
LEFT JOIN comments c  ON c.post_id = p.id
LEFT JOIN authors ca  ON ca.id = c.author_id
WHERE p.id = 42;
```

```
 Nested Loop Left Join (actual time=0.023..0.069 rows=5.00 loops=1)
   Buffers: shared hit=20
   ...
 Execution Time: 0.078 ms
```

As a document, it's one primary-key lookup:

```sql
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) SELECT doc FROM posts_doc WHERE id = 42;
```

```
 Index Scan using posts_doc_pkey on posts_doc (actual time=0.002..0.002 rows=1.00 loops=1)
   Buffers: shared hit=3
 Execution Time: 0.003 ms
```

Three pages touched instead of twenty, and the query ran in a small fraction of the time. Both are fast in absolute terms (everything was in memory), but the ratio is the point, and it grows when data comes from disk: every extra page is a potential random read. This is the real strength of the document model: **locality**. Everything the page needs sits in one place.

## Renaming an author

Now author 7 changes their name. Relationally:

```sql
UPDATE authors SET name = 'Ada Lovelace' WHERE id = 7;
```

```
UPDATE 1
Time: 0.142 ms
```

In the document model, the name was **copied** into every post they wrote and every comment they left. Both copies have to change:

```sql
-- posts they wrote
UPDATE posts_doc
SET doc = jsonb_set(doc, '{author,name}', '"Ada Lovelace"')
WHERE doc @> '{"author": {"id": 7}}';

-- comments they left, scattered across other people's posts
UPDATE posts_doc d
SET doc = jsonb_set(d.doc, '{comments}', (
        SELECT jsonb_agg(CASE WHEN c @> '{"author": {"id": 7}}'
                              THEN jsonb_set(c, '{author,name}', '"Ada Lovelace"')
                              ELSE c END ORDER BY i)
        FROM jsonb_array_elements(d.doc->'comments') WITH ORDINALITY AS e(c, i)))
WHERE d.doc @> '{"comments": [{"author": {"id": 7}}]}';
```

A typical run (commenters are picked at random, so your second count will differ a little):

```
UPDATE 100
Time: 26.333 ms
UPDATE 474
Time: 50.246 ms
```

Rewriting about 570 documents took over 500 times as long as updating one row, and the code is harder to get right. Forget one place the name was copied (say, a "recent comments" widget document), and the data is silently inconsistent.

This is the price of **denormalization**: you bought read speed and paid with write cost and the risk of stale copies.

```warn header="Copies drift"
Every denormalized copy is a promise to update it whenever the original changes. In a real codebase that promise is spread over many write paths, written by different people over years. If a piece of data changes independently of the thing it's embedded in, assume a copy will eventually be missed.
```

## How to decide

Ask three questions about each piece of data:

1. **How is it read?** If a page needs the whole thing at once, and the parts rarely change independently, a document fits: an order receipt, a product page snapshot, a saved form.
2. **How is it written?** If parts are updated independently or shared by many records (an author's name, a product price, a category), store them once and reference them.
3. **How many relationships?** Many-to-many relationships (students and courses, users and groups) have no natural side to embed. They want a relational model, or a graph model for deep traversals.

A frequent and sensible answer is **both**: a normalized source of truth, and denormalized **read models** built from it (cached documents, search indexes, precomputed feeds) that can be rebuilt from scratch when they go stale. You'll see this pattern again in [caching](info:caching-patterns) and [search ingestion](info:ingestion-pipelines).

```smart header="Embedding a snapshot on purpose"
Sometimes a copy is exactly what you want. An order line should store the price *at the time of purchase*, not reference the product's current price. That isn't denormalization for speed; it's recording a historical fact. The question is always whether the copy should follow the original or not.
```

## Where the flexibility goes

Document stores let you add a field without a migration. The cost moves elsewhere: every reader must cope with documents written in older shapes, where the field is missing, null, or in an older format. The schema still exists; it's now spread across application code. Relational schemas make you plan changes up front and, in return, give you one enforced definition of the shape. Either way, changing the shape of stored data is a problem of [evolving formats](info:api-evolution).

## What goes wrong in real systems

- **Embedding data that changes independently,** then finding stale copies.
- **Many-to-many relationships in documents,** with duplicated data on both sides.
- **A twelve-way join on a hot path,** where a denormalized read model would be right.
- **No plan for old document shapes** in a "schemaless" store.
- **Choosing by fashion** rather than by access pattern.

## Summary

- The relational model stores each fact once and joins at read time; the document model stores related data together for locality.
- On the same Postgres, reading a blog post as one document touched 3 pages instead of 20; renaming an author took one row update relationally and about 570 document rewrites as documents.
- Denormalization trades write cost and consistency risk for read speed. Copies drift.
- Decide per piece of data by how it's read, how it's written, and how many relationships it has. Often the answer is a normalized source of truth plus rebuildable read models.
- "Schemaless" moves the schema into application code; it doesn't remove it.

To go further, the optional deep dive on [graph data and recursive queries](info:graph-queries) covers data whose relationships have no fixed depth.
