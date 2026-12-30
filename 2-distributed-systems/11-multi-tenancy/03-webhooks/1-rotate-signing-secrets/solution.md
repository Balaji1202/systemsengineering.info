The trick is an overlap period in which the sender signs with both secrets, so the receiver can switch whenever it's ready:

```java
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;

public class RotatingVerifier {
    static String sign(byte[] secret, String id, long ts, byte[] body) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret, "HmacSHA256"));
        mac.update((id + "." + ts + ".").getBytes(StandardCharsets.UTF_8));
        return "v1," + Base64.getEncoder().encodeToString(mac.doFinal(body));
    }

    // Sender: during rotation, sign with every active secret, space-separated.
    static String signAll(List<byte[]> secrets, String id, long ts, byte[] body) throws Exception {
        var sigs = new ArrayList<String>();
        for (byte[] s : secrets) sigs.add(sign(s, id, ts, body));
        return String.join(" ", sigs);
    }

    // Receiver: accept if any signature in the header matches any secret we hold.
    static boolean verify(List<byte[]> secrets, String id, long ts, byte[] body, String header)
            throws Exception {
        for (byte[] secret : secrets) {
            byte[] expected = sign(secret, id, ts, body).getBytes(StandardCharsets.UTF_8);
            for (String candidate : header.trim().split(" +")) {
                if (MessageDigest.isEqual(expected, candidate.getBytes(StandardCharsets.UTF_8))) {
                    return true;
                }
            }
        }
        return false;
    }

    public static void main(String[] args) throws Exception {
        byte[] oldSecret = "old-secret-for-demo".getBytes();
        byte[] newSecret = "new-secret-for-demo".getBytes();
        byte[] body = "{\"type\":\"deal.updated\"}".getBytes();
        long ts = 1_767_052_800L;

        // Step 1: sender signs with both; receiver still has only the old secret.
        String header = signAll(List.of(oldSecret, newSecret), "evt_9", ts, body);
        System.out.println("receiver(old):      " + verify(List.of(oldSecret), "evt_9", ts, body, header));
        // Step 2: receiver deploys the new secret alongside the old one.
        System.out.println("receiver(old, new): "
                + verify(List.of(oldSecret, newSecret), "evt_9", ts, body, header));
        // Step 3: sender drops the old secret; receiver removes it afterwards.
        header = signAll(List.of(newSecret), "evt_10", ts, body);
        System.out.println("receiver(new):      " + verify(List.of(newSecret), "evt_10", ts, body, header));
        System.out.println("receiver(old) only: " + verify(List.of(oldSecret), "evt_10", ts, body, header));
    }
}
```

```
receiver(old):      true
receiver(old, new): true
receiver(new):      true
receiver(old) only: false
```

The steps:

1. The customer asks for rotation. You generate a new secret, show it once, and start signing with **both** old and new.
2. The customer deploys the new secret. Their receiver accepts either signature, so the deploy can happen at any time, on any number of servers, in any order.
3. After the customer confirms, or after a fixed overlap (say 24 hours), you drop the old secret. A receiver that still has only the old secret now fails, which is the point if the old secret leaked.

The receiver loops over every secret and every signature, and still compares each pair in constant time. Signing twice costs one extra HMAC per delivery, which is negligible.
