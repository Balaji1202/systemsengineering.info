First move run creation out of `main` in `SseClient`:

```java
static String startRun() throws Exception {
    var start = HttpRequest.newBuilder(URI.create("http://localhost:8080/runs"))
            .POST(HttpRequest.BodyPublishers.noBody()).build();
    String body = client.send(start, HttpResponse.BodyHandlers.ofString()).body();
    return body.replaceAll(".*\"run\":\"([^\"]+)\".*", "$1");
}
```

Then the sweep:

```java
import java.util.ArrayList;
import java.util.TreeSet;

public class ResumeSweep {
    public static void main(String[] args) throws Exception {
        int perfect = 0;
        for (int dropAfter = 1; dropAfter <= 59; dropAfter++) {
            String run = SseClient.startRun();
            var received = new ArrayList<Long>();
            long last = SseClient.read(run, 0, dropAfter, received);
            SseClient.read(run, last, Integer.MAX_VALUE, received);

            boolean ok = received.size() == 60 && new TreeSet<>(received).size() == 60;
            for (int i = 0; i < received.size(); i++) ok &= received.get(i) == i + 1;
            if (ok) perfect++;
            else System.out.println("drop after " + dropAfter + ": " + received);
        }
        System.out.println(perfect + " of 59 drop points: every event exactly once, in order");
    }
}
```

Two files now depend on each other, so compile them together and run the class:

```bash
javac -d out SseClient.java ResumeSweep.java
java -cp out ResumeSweep
```

```
59 of 59 drop points: every event exactly once, in order
```

It takes about three minutes, because each run takes 3 seconds. Note what the check covers: not only "no gaps and no duplicates", but also order, since a client applying events out of order is just as broken.
