importance: 4

---

# What do unused fields cost?

The product list screen shows only each product's name and price (and needs the id for links). Generate the same 3,000 products as in the article, serialize them once with all eight fields and once with only `id`, `name`, and `priceCents`, and compare the sizes, uncompressed and with gzip level 1.

Which saves more here: compression, or dropping fields? Which saves client CPU?
