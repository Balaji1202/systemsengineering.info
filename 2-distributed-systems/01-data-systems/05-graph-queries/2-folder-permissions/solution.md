```sql
CREATE TABLE folders (id int PRIMARY KEY, parent_id int REFERENCES folders(id), name text NOT NULL);
CREATE TABLE files   (id int PRIMARY KEY, folder_id int NOT NULL REFERENCES folders(id), name text NOT NULL);
CREATE TABLE grants  (user_id int NOT NULL, folder_id int NOT NULL REFERENCES folders(id),
                      PRIMARY KEY (user_id, folder_id));
CREATE INDEX ON folders(parent_id);
```

Walk **up** from the file's folder to the root, and check whether any folder on the way has a grant:

```sql
WITH RECURSIVE ancestors AS (
    SELECT f.folder_id AS id FROM files f WHERE f.id = 9001
    UNION                                        -- UNION: safe if folders ever form a cycle
    SELECT p.parent_id FROM folders p JOIN ancestors a ON p.id = a.id
    WHERE p.parent_id IS NOT NULL
)
SELECT EXISTS (
    SELECT 1 FROM grants g JOIN ancestors a ON g.folder_id = a.id
    WHERE g.user_id = 42
) AS can_read;
```

Walking up is the cheap direction: one row per level, using the primary key. The opposite approach (start from the user's grants and expand every folder below them) would touch far more rows for a user with access to a big tree.

At larger scale, a permission check on every request is worth caching, or keeping a precomputed "closure table" of (ancestor, descendant) pairs, which turns the check into a single join at the cost of more work when folders move. Revocation is the hard part for any cache: removing a grant must invalidate every cached decision below that folder.
