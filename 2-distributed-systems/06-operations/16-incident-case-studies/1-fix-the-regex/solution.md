```java
import java.util.regex.Pattern;

public class SafeRule {
    public static void main(String[] args) {
        Pattern slow = Pattern.compile(".*.*=.*;");
        Pattern fast = Pattern.compile("=[^;\\n]*+;");      // same question, no ambiguity

        String[] samples = {"a=1;", "a=1", "no equals;", "x;=y", "q=1\n;", "id=7; drop"};
        for (String s : samples) {
            boolean a = slow.matcher(s).find(), b = fast.matcher(s).find();
            System.out.printf("%-14s slow=%-5s fast=%-5s%n", s.replace("\n", "\\n"), a, b);
        }

        for (int n = 4_000; n <= 1_024_000; n *= 4) {
            String input = "x=" + "x".repeat(n);
            long start = System.nanoTime();
            boolean found = fast.matcher(input).find();
            long micros = (System.nanoTime() - start) / 1_000;
            System.out.printf("%,9d characters: %-5s %,6d µs%n", input.length(), found, micros);
        }
    }
}
```

A typical run:

```
a=1;           slow=true  fast=true
a=1            slow=false fast=false
no equals;     slow=false fast=false
x;=y           slow=false fast=false
q=1\n;         slow=false fast=false
id=7; drop     slow=true  fast=true
    4,002 characters: false    497 µs
   16,002 characters: false  1,090 µs
   64,002 characters: false  2,542 µs
  256,002 characters: false  2,574 µs
1,024,002 characters: false  3,461 µs
```

Why it's fast:

- The leading `.*.*` added nothing: `find()` already looks for a match starting anywhere. Removing them removes most of the ambiguity.
- `[^;\n]` can't consume the `;` it's looking for, so there's only one way to read the text between `=` and `;`.
- The possessive quantifier `*+` never gives characters back, so even a failed match doesn't backtrack.

A million characters now takes a few milliseconds where the original pattern, growing cubically from 19 seconds at 4,000 characters, would have needed years. For rules written by many people, a safer engineering answer is an engine without backtracking (Google's RE2, available for Java as `re2j`), which guarantees linear time for every pattern, plus a limit on input size.
