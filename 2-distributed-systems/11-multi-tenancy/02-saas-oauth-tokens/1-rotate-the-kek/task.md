importance: 4

---

# Rotate the key-encryption key

Security policy says the key-encryption key must be rotated once a year, and the old one retired. You have millions of encrypted tokens in `integration_connections`.

Extend `TokenVault` so that rotation is cheap:

- The KMS stand-in holds several **versions** of the KEK, and one is current.
- Each tenant's wrapped data key records which KEK version wrapped it.
- Rotation creates a new KEK version, re-wraps every tenant's data key with it, and removes the old version.

Show that after rotation the token's ciphertext hasn't changed, and that it still decrypts. Why does envelope encryption make this cheap?
