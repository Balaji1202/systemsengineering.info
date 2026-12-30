importance: 4

---

# Does the data survive?

Prove that your PostgreSQL data lives in the volume, not in the container:

1. In the `shop` database, create a table `notes` with one `text` column and insert a row.
2. Remove the container completely with `docker rm -f se-postgres`.
3. Start a new container with the same `docker run` command as in the article.
4. Check that the row is still there.

Then answer: what would have happened if the original `docker run` had no `-v` option?
