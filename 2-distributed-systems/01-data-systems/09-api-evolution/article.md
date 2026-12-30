# Evolving APIs without breaking clients

Here's a common bug. The backend team deploys a change. A few minutes later the app breaks for some users and not for others. The cause: those users' browsers are still running the **old JavaScript bundle**, or an old mobile app, talking to the **new** API. This is **deployment skew**: clients never all update at the same moment as the server.

When you own an API, you have to change it without breaking clients you don't control. This article turns the compatibility ideas from [encoding](info:encoding) into rules and techniques.

## Assume old and new coexist

At any moment in a real system:

- A **rolling deploy** runs old and new server instances side by side for minutes.
- **Clients** (browser tabs open for days, mobile apps, partner integrations) call the new server with old assumptions.
- **Stored data** (database rows, queue messages, cache entries) written by old code is read by new code.
- A **rollback** puts old code in front of data that new code already wrote.

So every change must be safe in both directions: new code reads old data (backward compatibility), and old code reads new data (forward compatibility).

## Safe changes and breaking changes

**Usually safe (additive):**

- Add an optional field to a response.
- Add an optional request field with a sensible default.
- Add a new endpoint.
- Add an enum value, **if** clients tolerate unknown values.
- Relax validation (accept more than before).

**Breaking (never in place):**

- Remove or rename a field.
- Change a field's type or meaning, even "just" its units.
- Make an optional request field required.
- Tighten validation (reject what you used to accept).
- Change the meaning of a status code or the shape of errors.
- **Reuse a field's number or name for something else.**

## The most dangerous one: reusing a field number

A Protobuf `User` message had field 3 as `email`. Someone cleans up: removes `email`, and gives number 3 to something new. Old messages still sit in a queue and in a table, with field 3 holding an email. What does new code read?

This uses the `Encodings` class from [the previous article](info:encoding) to write an old record, then reads it with two "new" versions of the schema:

```java
import java.nio.ByteBuffer;
import static java.nio.charset.StandardCharsets.UTF_8;

public class FieldReuse {
    public static void main(String[] args) {
        // A record written by version 1 months ago, still sitting in a queue or a table.
        byte[] old = Encodings.Proto.encode(new Encodings.User(42, "Ada Lovelace", "ada@example.com"));

        System.out.println("v3, field 3 is now int32 age:       " + readV3(old));
        System.out.println("v4, field 3 is now string nickname: " + readV4(old));
    }

    record UserV3(int id, String name, int age) {}
    record UserV4(int id, String name, String nickname) {}

    // message User { int32 id = 1; string name = 2; int32 age = 3; }
    static UserV3 readV3(byte[] data) {
        ByteBuffer in = ByteBuffer.wrap(data);
        int id = 0, age = 0;
        String name = "";
        while (in.hasRemaining()) {
            int tag = (int) Encodings.Proto.readVarint(in);
            int field = tag >>> 3, wireType = tag & 7;
            if (field == 1 && wireType == 0) id = (int) Encodings.Proto.readVarint(in);
            else if (field == 2 && wireType == 2) name = Encodings.Proto.readString(in);
            else if (field == 3 && wireType == 0) age = (int) Encodings.Proto.readVarint(in);
            else Encodings.Proto.skip(in, wireType);   // wrong wire type: treated as unknown and skipped
        }
        return new UserV3(id, name, age);
    }

    // message User { int32 id = 1; string name = 2; string nickname = 3; }
    static UserV4 readV4(byte[] data) {
        ByteBuffer in = ByteBuffer.wrap(data);
        int id = 0;
        String name = "", nickname = "";
        while (in.hasRemaining()) {
            int tag = (int) Encodings.Proto.readVarint(in);
            int field = tag >>> 3, wireType = tag & 7;
            if (field == 1 && wireType == 0) id = (int) Encodings.Proto.readVarint(in);
            else if (field == 2 && wireType == 2) name = Encodings.Proto.readString(in);
            else if (field == 3 && wireType == 2) nickname = Encodings.Proto.readString(in);
            else Encodings.Proto.skip(in, wireType);
        }
        return new UserV4(id, name, nickname);
    }
}
```

Save it next to `Encodings.java` and run `java -cp 'lib/*' FieldReuse.java`:

```
v3, field 3 is now int32 age:       UserV3[id=42, name=Ada Lovelace, age=0]
v4, field 3 is now string nickname: UserV4[id=42, name=Ada Lovelace, nickname=ada@example.com]
```

In version 3, the wire type didn't match (the old field was a string, the new one an integer), so the field was skipped, the email silently dropped, and the age defaulted to 0. Real Protobuf libraries behave the same way: a mismatched wire type is treated as an unknown field. No error.

Version 4 is the nightmare. Same wire type, so the old **email address is now shown as a nickname**: no crash, no log line, and personal data appearing in the wrong place. The wire format doesn't know what a field *means*, only its number and type.

That's why Protobuf schemas mark removed fields as `reserved`, which makes the compiler reject any future reuse:

```text
message User {
  reserved 3;
  reserved "email";
  int32  id   = 1;
  string name = 2;
}
```

The same principle applies to JSON field names, database columns, enum values, and event types: **retire names; never recycle them.**

## Tolerant readers

Additive changes are only safe if readers ignore what they don't understand. Jackson, by default, does the opposite. Here an old client reads two responses from a newer server: one with an extra `currency` field, one with a status value the client has never seen:

```java
import com.fasterxml.jackson.annotation.JsonEnumDefaultValue;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;

public class TolerantReader {
    // The new server added a field, and later a new status value.
    static final String NEW_FIELD = """
            {"id": 1001, "status": "PAID", "totalCents": 4999, "currency": "EUR"}""";
    static final String NEW_STATUS = """
            {"id": 1002, "status": "ON_HOLD", "totalCents": 1250, "currency": "EUR"}""";

    enum Status { PENDING, PAID, SHIPPED }
    record Order(long id, Status status, int totalCents) {}

    enum TolerantStatus { PENDING, PAID, SHIPPED, @JsonEnumDefaultValue UNKNOWN }
    @JsonIgnoreProperties(ignoreUnknown = true)
    record TolerantOrder(long id, TolerantStatus status, int totalCents) {}

    public static void main(String[] args) throws Exception {
        ObjectMapper strict = new ObjectMapper();
        ObjectMapper tolerant = new ObjectMapper()
                .enable(DeserializationFeature.READ_UNKNOWN_ENUM_VALUES_USING_DEFAULT_VALUE);

        for (String response : new String[]{NEW_FIELD, NEW_STATUS}) {
            try {
                System.out.println("strict:   " + strict.readValue(response, Order.class));
            } catch (Exception e) {
                System.out.println("strict:   " + e.getClass().getSimpleName());
            }
            System.out.println("tolerant: " + tolerant.readValue(response, TolerantOrder.class));
        }
    }
}
```

```
strict:   UnrecognizedPropertyException
tolerant: TolerantOrder[id=1001, status=PAID, totalCents=4999]
strict:   InvalidFormatException
tolerant: TolerantOrder[id=1002, status=UNKNOWN, totalCents=1250]
```

The strict reader failed on both, so each harmless server change would have been an outage for this client. The tolerant one ignores unknown properties and maps unknown enum values to `UNKNOWN`, which the client code then handles (show "Processing", say, rather than crash).

```smart header="Spring Boot's ObjectMapper"
A plain `new ObjectMapper()` fails on unknown properties, but the `ObjectMapper` that Spring Boot configures for you turns that check off. Code that works inside a Spring app can therefore break in a test or a small tool that creates its own mapper. Be explicit: annotate DTOs that cross a service boundary, or configure every mapper you create.
```

The same applies to clients in any language: give every `switch` over a server enum a `default` branch, and validate responses at the boundary so a bad shape fails loudly in one place instead of deep in the code that uses it.

## Expand, migrate, contract

You *can* rename a field or change its type. Just never in one step. The pattern is **expand, migrate, contract**:

1. **Expand:** add the new field next to the old one. Writers fill in both. Readers still use the old one.
2. **Migrate:** backfill old data. Move readers to the new field, falling back to the old one when it's missing. Wait until every client and every stored record has moved over.
3. **Contract:** once metrics show nothing reads the old field, stop writing it, then remove it.

It takes several deploys and some patience. In exchange, each step is small and individually reversible. Database columns follow the same steps: a one-step `ALTER TABLE ... RENAME COLUMN` breaks every running instance of the old code during a rolling deploy. ([Flyway](https://balaji1202.github.io/java.info/flyway.html) runs the migrations; it can't make a breaking one safe.)

## Rules that age well

- **Be tolerant in what you accept and careful in what you send.** Ignore unknown fields; never send a field with a new meaning under an old name.
- **Version for real redesigns only.** A new `/v2/` path is for a genuinely incompatible API. Inside a version, evolve additively.
- **Announce deprecations** with a date and with response headers: `Deprecation` says a resource is deprecated, `Sunset` says when it will stop working. Then measure who still calls it.
- **Return structured errors** that clients can branch on by code, not by parsing messages.
- **Check compatibility in CI.** Schema tools can compare a change against the last released schema and fail the build on breaking changes: `buf breaking` for Protobuf, diff tools for OpenAPI documents.
- **Test the rollback,** not only the deploy: old code must be able to read what new code wrote.

## What goes wrong in real systems

- **Renaming a field in one deploy,** breaking everyone on the old version.
- **Reusing a field name or number,** silently corrupting meaning.
- **No usage metrics for deprecated fields,** so nobody knows when removal is safe.
- **A reader that rejects unknown fields,** turning every additive change into an outage.
- **A rollback that can't read data the new version wrote.**

## Summary

- Old and new code, clients, and data always coexist. Every change must work in both directions.
- Additive changes (optional fields, new endpoints) are safe if readers tolerate unknown fields and enum values; removals, renames, type changes, and tightened validation are breaking.
- Never reuse a field number or name: an old email was silently read as a nickname. Mark removed Protobuf fields `reserved`.
- A plain Jackson `ObjectMapper` fails on unknown properties and unknown enum values. Configure readers to be tolerant.
- Make breaking changes with expand, migrate, contract, verifying with metrics before each step.
