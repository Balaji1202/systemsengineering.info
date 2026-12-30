Rotation only touches the small wrapped data keys, one per tenant, not the tokens. The tokens are encrypted with the data keys, and the data keys don't change; only the envelope around them does.

```java
import javax.crypto.*;
import javax.crypto.spec.*;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.*;

public class KekRotation {
    static final SecureRandom RANDOM = new SecureRandom();

    record Sealed(byte[] iv, byte[] ciphertext) {}
    record WrappedDek(int kekVersion, Sealed sealed) {}       // what the tenants table stores

    static Sealed seal(SecretKey key, byte[] plaintext, String aad) throws Exception {
        byte[] iv = new byte[12];
        RANDOM.nextBytes(iv);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, key, new GCMParameterSpec(128, iv));
        c.updateAAD(aad.getBytes(StandardCharsets.UTF_8));
        return new Sealed(iv, c.doFinal(plaintext));
    }

    static byte[] open(SecretKey key, Sealed s, String aad) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, s.iv()));
        c.updateAAD(aad.getBytes(StandardCharsets.UTF_8));
        return c.doFinal(s.ciphertext());
    }

    static SecretKey newKey() throws Exception {
        KeyGenerator gen = KeyGenerator.getInstance("AES");
        gen.init(256);
        return gen.generateKey();
    }

    // Stands in for a KMS: versioned keys, one current version for new wraps.
    static final Map<Integer, SecretKey> keks = new HashMap<>();
    static int currentKek;

    static WrappedDek wrap(SecretKey dek, String tenant) throws Exception {
        return new WrappedDek(currentKek,
                seal(keks.get(currentKek), dek.getEncoded(), "dek:" + tenant + ":v" + currentKek));
    }

    static SecretKey unwrap(WrappedDek w, String tenant) throws Exception {
        byte[] raw = open(keks.get(w.kekVersion()), w.sealed(), "dek:" + tenant + ":v" + w.kekVersion());
        return new SecretKeySpec(raw, "AES");
    }

    public static void main(String[] args) throws Exception {
        keks.put(1, newKey());
        currentKek = 1;

        SecretKey dek = newKey();
        WrappedDek stored = wrap(dek, "acme");
        String aad = "tenant=acme;provider=slack;connection=42";
        Sealed token = seal(dek, "rt-acme-slack-example".getBytes(StandardCharsets.UTF_8), aad);
        String tokenBefore = Base64.getEncoder().encodeToString(token.ciphertext());

        // Rotate: add version 2, make it current, re-wrap every tenant's data key.
        keks.put(2, newKey());
        currentKek = 2;
        stored = wrap(unwrap(stored, "acme"), "acme");
        keks.remove(1);                                       // retire the old key

        String tokenAfter = Base64.getEncoder().encodeToString(token.ciphertext());
        System.out.println("DEK now wrapped with KEK v" + stored.kekVersion());
        System.out.println("token ciphertext unchanged: " + tokenBefore.equals(tokenAfter));
        System.out.println("decrypted: "
                + new String(open(unwrap(stored, "acme"), token, aad), StandardCharsets.UTF_8));
    }
}
```

```
DEK now wrapped with KEK v2
token ciphertext unchanged: true
decrypted: rt-acme-slack-example
```

The KEK version is also part of the AAD for the wrapped key, so a wrapped key can't be relabeled as a different version.

With a few thousand tenants, rotation is a few thousand KMS calls, and it can run in the background while both versions are available: new wraps use the current version, unwraps use whatever version the row says. Only when no row references the old version do you retire it. Managed KMS products typically keep old key versions available for decryption automatically, which is the same idea.

Re-encrypting the tokens themselves would mean decrypting and rewriting millions of rows, racing with the refresh jobs that update them. If you ever need it (say, a tenant's data key may have leaked), do it per tenant: create a new data key and re-encrypt that tenant's tokens, which is a small, bounded job.
