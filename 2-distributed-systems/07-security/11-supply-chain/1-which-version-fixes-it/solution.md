```java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.TreeSet;
import java.util.regex.Pattern;

public class OsvFixes {
    static final Pattern COORD = Pattern.compile("([\\w.\\-]+):([\\w.\\-]+):jar:([\\w.\\-]+):\\w+");
    static final ObjectMapper JSON = new ObjectMapper();
    static final HttpClient HTTP = HttpClient.newHttpClient();

    public static void main(String[] args) throws Exception {
        for (String line : Files.readAllLines(Path.of(args[0]))) {
            var m = COORD.matcher(line);
            if (!m.find()) continue;
            String name = m.group(1) + ":" + m.group(2), version = m.group(3);
            String body = JSON.writeValueAsString(Map.of("version", version,
                    "package", Map.of("name", name, "ecosystem", "Maven")));
            var req = HttpRequest.newBuilder(URI.create("https://api.osv.dev/v1/query"))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(body)).build();
            JsonNode vulns = JSON.readTree(HTTP.send(req, HttpResponse.BodyHandlers.ofString()).body()).path("vulns");
            if (vulns.isEmpty()) continue;

            var fixes = new TreeSet<String>();                 // every "fixed" version any advisory mentions
            int noFix = 0;
            for (JsonNode v : vulns) {
                boolean fixed = false;
                for (JsonNode affected : v.path("affected")) {
                    if (!affected.path("package").path("name").asText().equals(name)) continue;
                    for (JsonNode range : affected.path("ranges")) {
                        for (JsonNode event : range.path("events")) {
                            if (event.has("fixed")) { fixes.add(event.get("fixed").asText()); fixed = true; }
                        }
                    }
                }
                if (!fixed) noFix++;
            }
            System.out.printf("%-45s %-8s %3d advisories, %d without a fix; fixed versions mentioned: %s%n",
                    name, version, vulns.size(), noFix, fixes);
        }
    }
}
```

```
org.apache.logging.log4j:log4j-core           2.14.1     8 advisories, 0 without a fix; fixed versions mentioned: [2.12.2, 2.12.3, 2.12.4, 2.15.0, 2.16.0, 2.17.0, 2.17.1, 2.25.3, 2.25.4, 2.3.1, 2.3.2]
org.apache.logging.log4j:log4j-api            2.14.1     1 advisories, 0 without a fix; fixed versions mentioned: [2.25.5, 2.26.1]
com.fasterxml.jackson.core:jackson-databind   2.9.8     60 advisories, 0 without a fix; fixed versions mentioned: [2.10.5.1, 2.12.6.1, ... 2.22.3, ... 3.1.4]
com.fasterxml.jackson.core:jackson-core       2.9.8      4 advisories, 0 without a fix; fixed versions mentioned: [2.13.0, 2.15.0, 2.18.11, 2.18.8, 2.21.4, 2.21.7, 2.22.3]
org.yaml:snakeyaml                            1.26       7 advisories, 0 without a fix; fixed versions mentioned: [1.31, 1.32, 2.0]
```

(Your output will list more versions as new advisories appear.)

The list is a mess on purpose: projects fix vulnerabilities on several release lines at once (log4j fixed Log4Shell in 2.3.x, 2.12.x and 2.15+ for different Java versions), each advisory has its own fixed version, and the set is sorted as strings, so `2.3.1` lands after `2.25.4`. "The smallest fixed version" isn't the answer either: 2.15.0 fixed the first Log4Shell advisory and was itself vulnerable to the next one.

What you actually want is the **newest version in a line you can use that is beyond every advisory's fix**. For log4j-core, the newest 2.x release (2.25.4 or later per this output, and log4j-api's advisory points at 2.25.5 / 2.26.1, so move both together to the newest available). For jackson-databind, the newest 2.x (2.22.3 or later), keeping `jackson-core` and `jackson-annotations` at the same version through Jackson's BOM; 3.x is a different major version with a different package name, a migration rather than an upgrade. Then **rescan**: the loop is scan, upgrade, rescan, until what's left is fixed or explicitly accepted. Real scanners parse versions properly and model the ranges; even so, read the advisory before choosing.
