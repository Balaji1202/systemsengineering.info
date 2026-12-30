importance: 5

---

# Questions as OR queries

The help-center search box gets questions like "how long do refunds take to reach my card", and `plainto_tsquery` returns nothing for them.

Write one SQL query that takes the question as text, turns it into an OR query of its own lexemes (stemmed, stop words removed), and returns the matching `help_articles` ranked with `ts_rank_cd` on the weighted `search` column.

What happens if the user types only stop words, such as "the"? Make sure that case returns an empty result instead of an error.

Hint: `to_tsvector` already does the stemming and stop-word removal for you, and `tsvector_to_array` turns its lexemes into a `text[]`.
