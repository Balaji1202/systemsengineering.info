# Event schemas

When a client and a server share a GraphQL schema or an OpenAPI spec, they rely on a contract both sides can check: a breaking change fails CI instead of production. Events need the same thing, and more, because an event **outlives the code that produced it**. Records sit in a log for days or months, and a consumer written next year may replay data written today.

[Encoding](info:encoding) and [API evolution](info:api-evolution) covered schema evolution in general. This article applies it to event streams: what a good event looks like, which changes are safe, how a schema registry enforces them, and how a Java consumer should read events it doesn't fully understand.

## What a good event looks like

Most well-designed events share an **envelope** around the business data:

```json
{
  "event_id": "7c1b8e9e-4c1f-4f0a-9d7e-2b8f3a1c5d10",
  "event_type": "order.placed",
  "event_version": 2,
  "occurred_at": "2026-12-30T09:15:02Z",
  "producer": "checkout-service",
  "trace_id": "892102032d83622f9e1a4b7c",
  "subject": { "order_id": 4821, "customer_id": 77 },
  "data": { "total_cents": 12900, "currency": "EUR", "channel": "WEB", "items": [ ... ] }
}
```

Each field earns its place:

- `event_id` is unique per event, so consumers can deduplicate redeliveries ([Delivery semantics](info:delivery-semantics)). It must be generated **once**, when the event is created, not on each send attempt.
- `event_type` is namespaced and in the past tense.
- `event_version` lets a consumer choose how to read the payload.
- `occurred_at` is when it happened in the real world. Consumers need it to order and group events correctly, whatever time they arrive; [Stream processing](info:stream-processing) builds on it.
- `trace_id` lets you follow one request across services, the event-driven replacement for a stack trace.
- `subject` holds the ids the event is about; one of them is usually the partition key.

Decisions to make deliberately:

- **Event-carried state or notification only?** Putting the data consumers need in the event (the order's items and totals) lets them act without calling you, and makes the event bigger and its shape a bigger contract. Sending only ids ("order 4821 changed, ask me for details") keeps events small but couples every consumer to your API and your availability.
- **Business facts, not database rows.** An event called `orders_row_updated` with every column couples consumers to your table. Publish `OrderPlaced`, `OrderShipped`.
- **Personal data.** Events live long, in logs many people can read, and are hard to delete. Keep personal data out of events when you can, or encrypt those fields with a per-customer key and delete the key when the customer asks to be forgotten ("crypto-shredding").

## Compatibility, from a consumer's point of view

Two directions, as in [Encoding](info:encoding):

- **Backward compatible**: a consumer using the **new** schema can read data written with the **old** one.
- **Forward compatible**: a consumer using the **old** schema can read data written with the **new** one.

Events need both more than request/response APIs do. A consumer you haven't upgraded yet will read events from the new producer (forward), and a new consumer will replay months of old events (backward).

Changes that are safe:

- **Add an optional field with a default.** Old readers ignore it; new readers use the default for old data.
- **Remove an optional field**, and never reuse its name or number for something else.

Changes that break someone:

- **Changing a field's type or meaning.** `amount` in euros becoming `amount` in cents breaks every reader silently.
- **Renaming a field.** To an old reader, it's a deleted field plus an unknown one. Do it as **expand and contract**: add the new field, have the producer write both, migrate consumers, then stop writing the old one.
- **Adding an enum value.** Old consumers that don't handle `KIOSK` will fail or misbehave. Give consumers a safe default for unknown values.
- **Making a field required.** A required field is a promise that it exists in every event, forever, including old ones being replayed.

## The schema registry

A **schema registry** (Confluent Schema Registry, Apicurio, AWS Glue Schema Registry) stores versions of each topic's schema, usually Avro, Protobuf or JSON Schema, and checks every new version against a **compatibility mode** before accepting it. Producers put a small **schema id** in front of each message; consumers fetch the schema by id and decode.

| Mode | Guarantee | Who upgrades first |
|---|---|---|
| `BACKWARD` | New schema can read data from the previous one | Consumers |
| `FORWARD` | Previous schema can read data from the new one | Producers |
| `FULL` | Both | Either |
| `..._TRANSITIVE` | The same, against **all** earlier versions, not just the last | |
| `NONE` | No check | |

For a topic you may replay from the beginning, a consumer can meet data from **any** past version, so use a transitive mode (`BACKWARD_TRANSITIVE` or `FULL_TRANSITIVE`). The point of a registry is that an incompatible change is rejected when someone tries to register it, in CI, instead of being discovered by a consumer at 3 a.m.

```smart header="Not run here"
This chapter doesn't run a registry. The modes above follow the registries' documented semantics. The rest of this article shows what's within reach of any consumer: reading JSON events defensively.
```

## A tolerant reader in Java

Many teams publish JSON events without a registry. Then the consumer's deserializer decides what happens when the producer evolves. With Jackson (`com.fasterxml.jackson.core:jackson-databind:2.23.1`), see [JSON](https://balaji1202.github.io/java.info/json.html) for the basics:

```java
import com.fasterxml.jackson.annotation.JsonEnumDefaultValue;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;

public class TolerantReader {
    enum Channel { WEB, MOBILE, @JsonEnumDefaultValue UNKNOWN }

    // The consumer was compiled against version 1 of order.placed
    record OrderPlaced(String eventId, String occurredAt, long orderId, long totalCents, Channel channel) {}

    static void read(ObjectMapper mapper, String label, String json) {
        try {
            System.out.println(label + mapper.readValue(json, OrderPlaced.class));
        } catch (Exception e) {
            System.out.println(label + e.getClass().getSimpleName());
        }
    }

    public static void main(String[] args) {
        // Written by version 2 of the producer: one adds a field, one uses a new enum value
        String newField = """
                {"eventId":"7c1b","occurredAt":"2026-12-30T09:15:02Z","orderId":4821,
                 "totalCents":12900,"channel":"WEB","couponCode":"WINTER"}""";
        String newEnum = """
                {"eventId":"7c1c","occurredAt":"2026-12-30T09:15:07Z","orderId":4822,
                 "totalCents":4500,"channel":"KIOSK"}""";
        // Written long ago, before totalCents existed
        String oldEvent = """
                {"eventId":"19aa","occurredAt":"2026-01-04T10:00:00Z","orderId":17,"channel":"WEB"}""";

        var strict = new ObjectMapper();
        read(strict, "strict,   new field: ", newField);
        read(strict, "strict,   new enum:  ", newEnum);

        var tolerant = new ObjectMapper()
                .configure(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, false)
                .configure(DeserializationFeature.READ_UNKNOWN_ENUM_VALUES_USING_DEFAULT_VALUE, true);
        read(tolerant, "tolerant, new field: ", newField);
        read(tolerant, "tolerant, new enum:  ", newEnum);
        read(tolerant, "tolerant, old event: ", oldEvent);
    }
}
```

```
strict,   new field: UnrecognizedPropertyException
strict,   new enum:  InvalidFormatException
tolerant, new field: OrderPlaced[eventId=7c1b, occurredAt=2026-12-30T09:15:02Z, orderId=4821, totalCents=12900, channel=WEB]
tolerant, new enum:  OrderPlaced[eventId=7c1c, occurredAt=2026-12-30T09:15:07Z, orderId=4822, totalCents=4500, channel=UNKNOWN]
tolerant, old event: OrderPlaced[eventId=19aa, occurredAt=2026-01-04T10:00:00Z, orderId=17, totalCents=0, channel=WEB]
```

In the Jackson 2 version used here, a default `ObjectMapper` is **strict**: it throws on a field it doesn't know. (Defaults can change between major versions, so set the features you rely on explicitly, as the tolerant mapper does.) In a consumer, that means the producer adding an optional field, the safest change there is, stops your consumer on the first new event, and every event behind it in the partition waits. The tolerant mapper ignores unknown fields and maps unknown enum values to `UNKNOWN`, so the consumer keeps going and can decide what `UNKNOWN` means.

Look at the last line, though. The old event has no `totalCents`, and the tolerant reader quietly produced `totalCents=0`: a primitive `long` can't be missing, so Jackson filled in zero. An order total of zero isn't "unknown"; it's wrong, and it flows into your reports without an error. Tolerance about **extra** data is good; tolerance about **missing** data must be a decision, field by field. The first task fixes it.

```warn header="Be liberal in what you ignore, strict in what you require"
Ignore fields you don't use. Handle unknown enum values explicitly. But for a field your logic depends on, make its absence an error (or an explicit `null` you check), not a silent default.
```

## Ownership and testing

- **One owner per topic.** Usually one service produces to a topic; enforce it with access control. A topic with ten writers is a table with no owner.
- **Name topics by domain and meaning**: `orders.placed`, `payments.captured`. Document the owner and the schema where people will find them: the registry, or a catalog.
- **Check compatibility in CI**, before merge, against the registry or against stored sample events.
- **Consumer-driven contract tests**: each consumer declares the fields it depends on, and the producer's build fails if a change would remove them.
- **Replay tests**: run a new consumer version against recorded events from every past version.

## What goes wrong

- **Schemaless JSON** drifting silently until a consumer breaks.
- **A registry with compatibility set to `NONE`** "to move faster".
- **A rename shipped in one step**: new field added and old field removed in the same release.
- **Strict deserializers** that stop on any unknown field, and **lenient ones** that turn missing data into zeros.
- **Personal data in events** with no plan for deletion.
- **Commands disguised as events**: `SendWelcomeEmail` published to a shared topic.

## Summary

- An event outlives its producer's code; its schema is a long-term contract with consumers you may not know.
- A good envelope has a unique `event_id`, a past-tense `event_type`, a version, `occurred_at`, a trace id and the subject's ids.
- Adding optional fields is safe; renaming, retyping, new enum values and new required fields break someone. Rename with expand and contract.
- A schema registry rejects incompatible versions up front. Use a transitive mode on topics you may replay.
- A Java consumer should ignore unknown fields, map unknown enum values to a default, and refuse to invent values for missing fields it depends on.
