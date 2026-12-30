Let `java.time` do it: build a `ZonedDateTime` from the local date, time and zone, then convert to UTC.

```java
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZoneId;
import java.time.ZonedDateTime;

public class DigestTime {
    // The instant to send a "9:00 local time" digest on the given date.
    static ZonedDateTime sendAt(LocalDate date, LocalTime localTime, ZoneId zone) {
        return ZonedDateTime.of(date, localTime, zone);       // resolves gaps and overlaps
    }

    public static void main(String[] args) {
        var users = new String[] {"America/New_York", "Europe/Berlin", "Asia/Kolkata"};
        // The US moves clocks forward on 2027-03-14, the EU on 2027-03-28.
        for (var day : new LocalDate[] {LocalDate.of(2027, 3, 13), LocalDate.of(2027, 3, 15)}) {
            for (var zone : users) {
                var at = sendAt(day, LocalTime.of(9, 0), ZoneId.of(zone));
                System.out.printf("%s %-17s -> %s UTC%n", day, zone,
                        at.withZoneSameInstant(ZoneId.of("UTC")).toLocalTime());
            }
        }
        var gap = sendAt(LocalDate.of(2027, 3, 14), LocalTime.of(2, 30),
                ZoneId.of("America/New_York"));
        System.out.println("02:30 on 2027-03-14 in New York becomes " + gap.toLocalTime());
    }
}
```

```
2027-03-13 America/New_York  -> 14:00 UTC
2027-03-13 Europe/Berlin     -> 08:00 UTC
2027-03-13 Asia/Kolkata      -> 03:30 UTC
2027-03-15 America/New_York  -> 13:00 UTC
2027-03-15 Europe/Berlin     -> 08:00 UTC
2027-03-15 Asia/Kolkata      -> 03:30 UTC
02:30 on 2027-03-14 in New York becomes 03:30
```

The New York send moves from 14:00 to 13:00 UTC across the change, while Berlin (which changes two weeks later) and Kolkata (no daylight saving) stay put. A system that stored "14:00 UTC" once per user would send the New York digest at 10 am for the rest of the summer.

So store the user's **time zone name** (`America/New_York`), never a fixed UTC offset, and compute `send_at` for each occurrence. For a time inside a gap, `ZonedDateTime.of` moves it forward by the length of the gap (02:30 becomes 03:30); for a time inside an overlap (when clocks go back, 01:30 happens twice), it picks the earlier offset. Both are reasonable defaults for a digest, but decide deliberately, and write a test for each.
