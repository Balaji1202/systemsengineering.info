importance: 5

---

# Fix the Dockerfile

This Dockerfile works, but every build after a one-line code change re-downloads all dependencies, and the image has two other problems. Find all three and fix them.

```dockerfile
FROM maven:3-eclipse-temurin-25
WORKDIR /app
COPY . .
COPY settings-with-token.xml /root/.m2/settings.xml
RUN mvn -B package -DskipTests && rm /root/.m2/settings.xml
ENTRYPOINT ["java", "-jar", "target/orders.jar"]
```

`settings-with-token.xml` contains a token for a private Maven repository.
