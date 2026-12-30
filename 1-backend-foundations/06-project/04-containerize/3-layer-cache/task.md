importance: 3

---

# Prove the layer cache works

Build the image, change one line in `Api.java` (a log message), and build again with `docker build --progress=plain`. Which steps say `CACHED`? Now move `COPY src ./src` above `RUN mvn -B -q dependency:go-offline` and repeat. What changes, and why?
