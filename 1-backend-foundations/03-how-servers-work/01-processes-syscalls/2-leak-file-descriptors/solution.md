```java
import java.io.FileInputStream;
import java.util.ArrayList;

public class FdLeak {
    public static void main(String[] args) throws Exception {
        var open = new ArrayList<FileInputStream>();
        try {
            while (true) {
                open.add(new FileInputStream("/etc/hostname"));   // never closed
            }
        } catch (Exception e) {
            System.out.println("opened " + open.size() + " files, then: " + e);
        }
    }
}
```

A run in the lab container:

```
opened 252 files, then: java.io.FileNotFoundException: /etc/hostname (Too many open files)
```

The kernel refused the 257th descriptor. The program got 252, not 256, because the process already held a few: stdin, stdout and stderr, plus the JDK's own class file (`lib/modules`). Java reports `EMFILE` as a `FileNotFoundException` with "Too many open files" in the message, which is misleading: the file exists.

To tell a leak from real load, watch the count over time with `ls /proc/PID/fd | wc -l` (or `lsof -p PID | wc -l` on macOS):

- A **leak** climbs steadily and never comes down, even when traffic drops.
- **Real concurrency** follows the number of active connections: it rises under load and falls afterwards.

The fix for a leak is `try`-with-resources around every stream, socket and JDBC object. The fix for real load is a higher limit (and checking that the server copes with that many connections, which [the C10k problem](info:c10k) is about).
