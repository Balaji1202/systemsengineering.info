importance: 4

---

# Find certificates about to expire

Write `CertExpiry.java` that takes keystore files as arguments and prints, for each certificate that has a private key in it (your own certificates, not the trusted CA copies), its subject and the number of days until it expires. Flag anything under 14 days with `ALERT` and anything past its date with `EXPIRED`.

Run it over the keystores from the article. How would you turn this into an alert that pages someone before the outage?
