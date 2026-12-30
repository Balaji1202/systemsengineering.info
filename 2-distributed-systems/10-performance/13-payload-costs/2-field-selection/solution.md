```java
import java.nio.charset.StandardCharsets;
import java.util.*;

// Compares the full product list with only the fields a list screen shows.
public class Fields {
    record Product(String id, String sku, String name, int priceCents, int stock,
                   String rating, String description, String updatedAt) {}

    public static void main(String[] args) throws Exception {
        var products = generate(3_000);
        String full = toJson(products, Set.of("id", "sku", "name", "priceCents", "stock",
                                              "rating", "description", "updatedAt"));
        String slim = toJson(products, Set.of("id", "name", "priceCents"));
        for (var e : Map.of("all fields", full, "id,name,priceCents", slim).entrySet()) {
            byte[] raw = e.getValue().getBytes(StandardCharsets.UTF_8);
            System.out.printf("%-20s %,9d bytes, gzip level 1: %,9d bytes%n",
                e.getKey(), raw.length, Compress.gzip(raw, 1).length);
        }
    }

    static String toJson(List<Product> products, Set<String> fields) {
        var sb = new StringBuilder("[");
        for (var p : products) {
            if (sb.length() > 1) sb.append(',');
            var parts = new ArrayList<String>();
            if (fields.contains("id")) parts.add("\"id\":\"" + p.id() + "\"");
            if (fields.contains("sku")) parts.add("\"sku\":\"" + p.sku() + "\"");
            if (fields.contains("name")) parts.add("\"name\":\"" + p.name() + "\"");
            if (fields.contains("priceCents")) parts.add("\"priceCents\":" + p.priceCents());
            if (fields.contains("stock")) parts.add("\"stock\":" + p.stock());
            if (fields.contains("rating")) parts.add("\"rating\":" + p.rating());
            if (fields.contains("description")) parts.add("\"description\":\"" + p.description() + "\"");
            if (fields.contains("updatedAt")) parts.add("\"updatedAt\":\"" + p.updatedAt() + "\"");
            sb.append('{').append(String.join(",", parts)).append('}');
        }
        return sb.append(']').toString();
    }

    static List<Product> generate(int n) {
        var rnd = new Random(1);
        String[] adjectives = {"oak", "walnut", "steel", "linen", "velvet", "rattan", "marble", "glass"};
        String[] items = {"side table", "armchair", "floor lamp", "bookshelf", "rug", "bed frame", "desk"};
        String[] phrases = {"hand finished", "ships in 3 days", "assembly required", "easy to clean",
                            "fits small spaces", "made in Portugal", "sustainably sourced", "two year warranty"};
        var list = new ArrayList<Product>();
        for (int i = 0; i < n; i++) {
            var desc = new StringBuilder();
            for (int w = 0; w < 3; w++) desc.append(phrases[rnd.nextInt(phrases.length)]).append(". ");
            list.add(new Product(new UUID(rnd.nextLong(), rnd.nextLong()).toString(),
                "SKU-" + (100_000 + rnd.nextInt(900_000)),
                adjectives[rnd.nextInt(adjectives.length)] + " " + items[rnd.nextInt(items.length)],
                1_000 + rnd.nextInt(200_000), rnd.nextInt(500),
                String.format("%.1f", 1 + rnd.nextDouble() * 4), desc.toString(),
                "2026-%02d-%02dT00:00:00Z".formatted(1 + rnd.nextInt(12), 1 + rnd.nextInt(28))));
        }
        return list;
    }
}
```

It uses `Compress.gzip` from the article. A run:

```
all fields             715,954 bytes, gzip level 1:   182,504 bytes
id,name,priceCents     267,776 bytes, gzip level 1:    99,915 bytes
```

Compression alone (716 KB → 183 KB) saves more bytes on the wire than dropping fields alone (716 KB → 268 KB): the dropped fields were the repetitive, easily compressed ones. Together they give 100 KB, about 7 times smaller than the original.

But only dropping fields saves CPU **everywhere**: the server serializes less, there's less to compress, and the client decompresses and parses 268 KB instead of 716 KB and creates fewer objects. On a mid-range phone, JSON parse time grows with the uncompressed size, so field selection helps where compression can't. Do both.
