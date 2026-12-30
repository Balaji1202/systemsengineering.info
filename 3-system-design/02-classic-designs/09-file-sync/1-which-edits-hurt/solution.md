Add a helper that removes and inserts bytes at a position, and three experiments (rename the class to `ChunkingEdits` and its method references, or edit `Chunking` in place):

```java
    static byte[] splice(byte[] data, int at, int remove, byte[] insert) {
        byte[] out = new byte[data.length - remove + insert.length];
        System.arraycopy(data, 0, out, 0, at);
        System.arraycopy(insert, 0, out, at, insert.length);
        System.arraycopy(data, at + remove, out, at + insert.length, data.length - at - remove);
        return out;
    }

    public static void main(String[] args) throws Exception {
        byte[] before = new byte[100 * 1024 * 1024];
        new Random(1).nextBytes(before);

        System.out.println("delete 100 bytes in the middle:");
        byte[] deleted = splice(before, before.length / 2, 100, new byte[0]);
        compare("  fixed 1 MiB", before, deleted, ChunkingEdits::fixed);
        compare("  content-defined", before, deleted, ChunkingEdits::contentDefined);

        System.out.println("append 1 KiB at the end:");
        byte[] appended = splice(before, before.length, 0, new byte[1024]);
        compare("  fixed 1 MiB", before, appended, ChunkingEdits::fixed);
        compare("  content-defined", before, appended, ChunkingEdits::contentDefined);

        System.out.println("overwrite 10 bytes in place at offset 1,000:");
        byte[] overwritten = before.clone();
        System.arraycopy("NEW BYTES!".getBytes(), 0, overwritten, 1000, 10);
        compare("  fixed 1 MiB", before, overwritten, ChunkingEdits::fixed);
        compare("  content-defined", before, overwritten, ChunkingEdits::contentDefined);
    }
```

```
delete 100 bytes in the middle:
  fixed 1 MiB        100 chunks,  50 must be uploaded after the edit
  content-defined     72 chunks,   1 must be uploaded after the edit
append 1 KiB at the end:
  fixed 1 MiB        101 chunks,   1 must be uploaded after the edit
  content-defined     72 chunks,   1 must be uploaded after the edit
overwrite 10 bytes in place at offset 1,000:
  fixed 1 MiB        100 chunks,   1 must be uploaded after the edit
  content-defined     72 chunks,   1 must be uploaded after the edit
```

(The format string was widened to `%-18s` for the indented labels.)

**The rule:** fixed-size chunking breaks for every chunk *after* a change in length. A deletion in the middle re-uploads the second half; an insertion near the start re-uploads everything. Appends and same-length overwrites shift nothing, so fixed chunks handle them perfectly.

**Real files:**

- **Appends:** logs, some databases' write-ahead files, growing CSV exports. Fixed chunks are fine.
- **In-place overwrites:** virtual machine disk images, database data files, many binary formats with fixed-size pages. Fixed chunks are fine, and their alignment with the format's pages is even an advantage.
- **Insertions and deletions anywhere:** text, source code, most documents, and container formats like ZIP-based office files (which also recompress, so even content-defined chunking helps less there). This is where content-defined chunking pays off.

Content-defined chunking did as well as fixed in every case here, at the price of hashing every byte with the rolling hash, which is why it's the usual default for a general-purpose sync product.
