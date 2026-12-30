```java
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;

public class Failures {
    public static void main(String[] args) {
        tryConnect("no-such-host.invalid", 443);    // DNS has no answer
        tryConnect("localhost", 9);                 // nothing listens on port 9
        tryConnect("10.255.255.1", 443);            // packets go nowhere
    }

    static void tryConnect(String host, int port) {
        long start = System.nanoTime();
        try (var socket = new Socket()) {
            InetAddress address = InetAddress.getByName(host);
            socket.connect(new InetSocketAddress(address, port), 3_000);
            System.out.println(host + ": connected");
        } catch (Exception e) {
            System.out.printf("%s:%d -> %s after %d ms%n", host, port, e, (System.nanoTime() - start) / 1_000_000);
        }
    }
}
```

A run in the Linux lab:

```
no-such-host.invalid:443 -> java.net.UnknownHostException: no-such-host.invalid: Name or service not known after 24 ms
localhost:9 -> java.net.ConnectException: Connection refused (connect failed) after 3 ms
10.255.255.1:443 -> java.net.SocketTimeoutException: Connect timed out after 3003 ms
```

- `.invalid` is a reserved name that never resolves, so DNS fails before any connection is tried.
- On `localhost:9` the kernel answered at once with a reset: the machine is there, nothing listens on the port.
- `10.255.255.1` is a private address that nothing answers, so the SYN is never acknowledged and only our timeout ends the wait.

The third is the dangerous one. Refusals fail in milliseconds; a black hole holds the calling thread until the timeout, which without one is more than two minutes on Linux. Under load, every request thread ends up stuck there.
