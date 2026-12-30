```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.time.Instant;

public class SmokeTest {
    public static void main(String[] args) throws Exception {
        String baseUrl = args[0], expectedSha = args[1];
        var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
        var request = HttpRequest.newBuilder(URI.create(baseUrl + "/version"))
                .timeout(Duration.ofSeconds(2))
                .build();

        Instant deadline = Instant.now().plusSeconds(30);
        String lastProblem = "no attempt";
        while (Instant.now().isBefore(deadline)) {
            try {
                var response = client.send(request, HttpResponse.BodyHandlers.ofString());
                if (response.statusCode() != 200) {
                    lastProblem = "status " + response.statusCode();
                } else if (!response.body().contains("\"version\":\"" + expectedSha + "\"")) {
                    lastProblem = "wrong version: " + response.body().strip();
                } else {
                    System.out.println("ok: " + response.body().strip());
                    return;
                }
            } catch (java.io.IOException e) {
                lastProblem = e.getClass().getSimpleName() + " " + e.getMessage();
            }
            Thread.sleep(1000);
        }
        System.out.println("smoke test failed: " + lastProblem);
        System.exit(1);
    }
}
```

Against the staging container from the article:

```bash
java SmokeTest.java http://localhost:8081 3f9a1c2; echo "exit $?"
java SmokeTest.java http://localhost:8081 0000000; echo "exit $?"
```

```
ok: {"service":"orders","version":"3f9a1c2","env":"staging","db":"db.staging.internal"}
exit 0
smoke test failed: wrong version: {"service":"orders","version":"3f9a1c2","env":"staging","db":"db.staging.internal"}
exit 1
```

The second run takes the full 30 seconds before failing, which is what you want right after a deploy: an old instance still answering is a reason to wait, not yet a failure. A string check is enough for a smoke test; a real one might parse the JSON with Jackson and also check a database-backed endpoint.

Checking the version, not just "is it up?", catches a whole class of silent failures: a deploy that "succeeded" while the old version kept serving.
