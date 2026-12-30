importance: 3

---

# Count the retries

A user taps "Save" in a mobile app. The request goes through four layers, and each one retries a failed call up to 3 times in total (one attempt plus two retries):

- the app's HTTP client calls the API gateway,
- the gateway calls the profile service,
- the profile service calls the database through its driver, which also retries.

The database is down. How many times does it get called because of that one tap? What would you change?
