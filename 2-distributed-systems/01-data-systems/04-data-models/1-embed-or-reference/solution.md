1. **Reference** (or embed and accept staleness). The display name changes independently of the review, and users expect old reviews to show their current name.
2. **Embed.** The order must record the price the customer actually paid, not today's price. This is a historical fact, not a cache.
3. **Reference.** Renaming a category should rename it everywhere; it's shared by many products.
4. **Embed.** Like the price, the order records where it was shipped at the time. If the customer later moves, old orders must keep the old address.
5. **Embed** if tags are just labels read with the post; **reference** a `tags` table if tags have their own data (description, renames, counts) or are queried across posts. A common middle ground is a `text[]` column with a GIN index.

Items 2 and 4 show the key question: should the copy follow the original when it changes? If not, embedding isn't denormalization at all.
