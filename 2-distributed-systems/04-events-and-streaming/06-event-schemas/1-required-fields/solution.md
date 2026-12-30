```java
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Objects;

public class RequiredFields {
    // Fields the logic depends on are boxed and checked; optional ones may be null.
    record OrderPlaced(String eventId, String occurredAt, Long orderId, Long totalCents, String couponCode) {
        OrderPlaced {
            Objects.requireNonNull(eventId, "eventId");
            Objects.requireNonNull(orderId, "orderId");
            Objects.requireNonNull(totalCents, "totalCents");
        }
    }

    public static void main(String[] args) {
        var mapper = new ObjectMapper().configure(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, false);
        String[] events = {
                """
                {"eventId":"7c1b","occurredAt":"2026-12-30T09:15:02Z","orderId":4821,"totalCents":12900}""",
                """
                {"eventId":"19aa","occurredAt":"2026-01-04T10:00:00Z","orderId":17}"""
        };
        for (String json : events) {
            try {
                System.out.println("ok:       " + mapper.readValue(json, OrderPlaced.class));
            } catch (Exception e) {
                System.out.println("rejected: " + e.getClass().getSimpleName() + ": " + e.getCause().getMessage());
            }
        }
    }
}
```

```
ok:       OrderPlaced[eventId=7c1b, occurredAt=2026-12-30T09:15:02Z, orderId=4821, totalCents=12900, couponCode=null]
rejected: ValueInstantiationException: totalCents
```

Boxed types (`Long` instead of `long`) can be `null`, so a missing field stays visibly missing instead of becoming `0`. The record's compact constructor runs during deserialization and rejects what the logic can't work without; Jackson wraps the `NullPointerException` in a `ValueInstantiationException` whose cause names the field. Optional fields like `couponCode` aren't checked.

Jackson also has `DeserializationFeature.FAIL_ON_MISSING_CREATOR_PROPERTIES`, which rejects any missing constructor parameter. It's all or nothing, so you'd then need to mark every optional field explicitly; checking the required ones in the constructor states the contract in one place.

A rejected event must not stop the partition, and must not disappear either. Send it to a **dead-letter topic** with the error, commit past it, and alert, so someone can fix the cause and replay it. [Shipping behind a flag](info:ship-behind-a-flag) shows a dead-letter consumer.
