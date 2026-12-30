One regular expression with an alternative per kind of identifier:

```java
import java.util.regex.Pattern;

public class QueryRouter {
    record Weights(double keyword, double semantic) {}

    // A token with a digit, an underscore, a dot or dash inside, or written in capitals or camelCase.
    static final Pattern IDENTIFIER = Pattern.compile(
            "\\b(?=\\w*\\d)[\\w.-]{3,}\\b"         // PAY-402, v2.3.1, SKU 88231
            + "|\\b[A-Z]{4,}\\b"                    // ECONNRESET
            + "|\\b\\w+_\\w+\\b"                    // snake_case
            + "|\\b[a-z]+[A-Z]\\w*\\b"              // camelCase
            + "|\"[^\"]+\"");                       // a quoted phrase

    static Weights route(String query) {
        if (IDENTIFIER.matcher(query).find()) return new Weights(1.0, 0.3);
        if (query.trim().split("\\s+").length >= 5) return new Weights(0.5, 1.0);
        return new Weights(1.0, 1.0);
    }

    public static void main(String[] args) {
        for (String q : new String[] {
                "ECONNRESET on checkout",
                "error PAY-402",
                "upgrade to v2.3.1",
                "why does getUserById return null",
                "\"gift card\" expired",
                "how long do refunds take to reach my card",
                "refund policy"}) {
            System.out.printf("%-45s %s%n", q, route(q));
        }
    }
}
```

```
ECONNRESET on checkout                        Weights[keyword=1.0, semantic=0.3]
error PAY-402                                 Weights[keyword=1.0, semantic=0.3]
upgrade to v2.3.1                             Weights[keyword=1.0, semantic=0.3]
why does getUserById return null              Weights[keyword=1.0, semantic=0.3]
"gift card" expired                           Weights[keyword=1.0, semantic=0.3]
how long do refunds take to reach my card     Weights[keyword=0.5, semantic=1.0]
refund policy                                 Weights[keyword=1.0, semantic=1.0]
```

Pass the result to `fuse(keywordList, w.keyword(), semanticList, w.semantic())` from the article.

Rules like these are guesses. To find out whether they help:

1. Collect real queries from the search logs and label the right results for a few hundred of them.
2. Tag each query with the route it would get.
3. Measure recall@5 per route with equal weights and with routed weights. Choose the weights on one half of the queries and report on the other half.
4. Keep routing only where it wins, and log the route with every search so you can see later how many queries take each path.

A route that helps identifier queries a lot but covers 2% of traffic may still be worth it, if those are the queries support engineers depend on.
