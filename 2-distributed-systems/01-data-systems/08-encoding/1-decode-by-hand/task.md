importance: 4

---

# Decode by hand

A service received this Protobuf message for the `User` schema in the article (fields 1 to 3), written by a newer version of the code:

```
08 96 01 12 03 42 6f 62 22 02 46 52
```

Decode it by hand. What's the id? Which field does the old code not know, and what's its value? Check your answer with `Encodings.Proto.decode`.
