1. **During embedding.** No transaction has started for `doc-12`, so the tables still hold its previous version and previous hash. Searches keep returning the old content. The next run sees a hash mismatch and processes `doc-12` again, calling the model for all its new chunks, including the 5 it already paid for.
2. **After the commit.** `doc-12` is fully replaced: new chunks and new hash, committed together. Documents after it are still old. The next run skips `doc-1` through `doc-12` with zero calls and continues from `doc-13`. Nothing is lost and nothing is duplicated.
3. **Before the delete.** Every document is up to date, but documents removed from the source are still in the index and still searchable. The next run deletes them. This is the case to worry about if the removed document was confidential: it stays visible until the next successful run, so alert when runs fail or stop.

The waste is in case 1: embeddings computed but not committed are lost, because the only place they're stored is the `chunks` row written at commit. The same happens when a paragraph moves from one document to another, since `known` is loaded per document.

Store embeddings in a cache keyed by what determines them, independent of any document:

```sql
CREATE TABLE embedding_cache (
    model        text NOT NULL,
    content_hash text NOT NULL,
    embedding    vector(384) NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (model, content_hash)
);
```

Write each embedding to the cache as soon as the model returns it, with `INSERT ... ON CONFLICT DO NOTHING` in autocommit mode, and look chunks up there before calling the model. A crash now loses at most the call in flight, and identical text anywhere in the corpus (boilerplate, a copied section, a moved paragraph) is embedded once per model. Clean the cache now and then by deleting entries no chunk refers to.
