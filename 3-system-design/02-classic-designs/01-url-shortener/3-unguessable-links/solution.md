**1. No.** The Feistel shuffle hides order from a casual scraper, but it isn't a vetted cipher and its security rests on a secret that every API server holds. And even a perfect permutation over a 40-bit space doesn't help when the space is densely used: with 1 billion valid codes out of 1.1 trillion, one random guess in 1,100 hits *some* link. For capability URLs, the code itself must carry enough randomness.

**2. Count the guesses and the targets.**

- Guesses in a year: 1,000/s × 31.5 million s ≈ 3.2 × 10¹⁰.
- Each guess hits a valid link with probability (valid links) / (space) = 10⁹ / N.
- Expected hits ≈ 3.2 × 10¹⁰ × 10⁹ / N. We want this below 10⁻⁶, so N > 3.2 × 10²⁵.

Each base-62 character carries log2(62) ≈ 5.95 bits. 3.2 × 10²⁵ ≈ 2^85, so we need at least 85 / 5.95 ≈ 15 characters. Round up to **16 to 22 characters** from `SecureRandom` (22 characters is about 128 bits, a common choice that leaves a wide margin).

```java
import java.security.SecureRandom;

public class CapabilityCode {
    static final String ALPHABET =
            "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    static final SecureRandom RANDOM = new SecureRandom();

    static String next(int length) {
        var sb = new StringBuilder(length);
        for (int i = 0; i < length; i++) {
            sb.append(ALPHABET.charAt(RANDOM.nextInt(62)));
        }
        return sb.toString();
    }

    public static void main(String[] args) {
        System.out.println(next(22));
    }
}
```

Also rate limit failed lookups per client ([Rate limiting](info:rate-limiting)): cutting the attacker from 1,000 to 10 guesses per second buys two more orders of magnitude. And keep the unique constraint: random codes this long will practically never collide, but checking costs nothing.
