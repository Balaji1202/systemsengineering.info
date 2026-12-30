- `08`: field 1, varint. The varint is `96 01`. The first byte has its top bit set, so another byte follows. The low 7 bits of `0x96` are `0x16` = 22; the next byte, `01`, is worth 1 × 128. So the id is 22 + 128 = **150**.
- `12 03 42 6f 62`: field 2, length-delimited, 3 bytes: "Bob".
- `22 02 46 52`: `0x22` = 34 = `(4 << 3) | 2`, so **field 4**, length-delimited, 2 bytes: "FR". The old code doesn't know field 4 (in the newer schema it's probably `country`), so it skips those 4 bytes.

There's no field 3, so the old code reads `email` as the default, the empty string.

Check it, with `Encodings.java` in the same directory:

```java
public class DecodeCheck {
    public static void main(String[] args) {
        byte[] msg = java.util.HexFormat.of().parseHex("0896011203426f6222024652");
        System.out.println(Encodings.Proto.decode(msg));
    }
}
```

```
User[id=150, name=Bob, email=]
```
