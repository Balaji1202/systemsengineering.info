```java
import java.io.FileInputStream;
import java.security.KeyStore;
import java.security.cert.X509Certificate;
import java.time.Duration;
import java.time.Instant;
import java.util.Collections;

public class CertExpiry {
    public static void main(String[] args) throws Exception {
        char[] pw = System.getenv("KEYSTORE_PASSWORD").toCharArray();
        for (String file : args) {
            KeyStore ks = KeyStore.getInstance("PKCS12");
            try (var in = new FileInputStream(file)) { ks.load(in, pw); }
            for (String alias : Collections.list(ks.aliases())) {
                if (!ks.isKeyEntry(alias)) continue;                 // our own certificates, not trusted CAs
                var cert = (X509Certificate) ks.getCertificate(alias);
                long days = Duration.between(Instant.now(), cert.getNotAfter().toInstant()).toDays();
                String flag = days < 0 ? "EXPIRED" : days < 14 ? "ALERT" : "";
                System.out.printf("%-18s %-34s %5d days  %s%n",
                        file, cert.getSubjectX500Principal().getName(), days, flag);
            }
        }
    }
}
```

```bash
java CertExpiry.java server.p12 billing.p12 expired.p12 ca.p12
```

```
server.p12         CN=localhost                           29 days  
billing.p12        CN=billing-service                     29 days  
expired.p12        CN=billing-service                     -2 days  EXPIRED
ca.p12             CN=Internal CA                        364 days
```

`isKeyEntry` skips the CA certificate that each keystore holds as part of its chain, so only certificates this service presents are reported. The CA's own keystore does count, and its expiry matters most: when the CA expires, every certificate it signed stops validating at once.

For alerting, don't parse console output. Expose a gauge per certificate (`cert_expiry_days{subject="CN=billing-service"}`) from each service, the way [the observability article](info:observability-red) exposes other metrics, and alert when it drops below 14 days (a ticket) and below 3 days (a page). Also alert when the metric *disappears*: a service that stopped reporting can't warn you.
