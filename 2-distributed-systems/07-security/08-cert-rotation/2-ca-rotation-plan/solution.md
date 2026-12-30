1. **Create the new CA**, with its key in an HSM or managed CA service this time. Done when it can sign a test CSR.
2. **Ship a trust bundle containing both CAs** to all 40 services. Done when every service reports (a metric, or a health endpoint) the new bundle's fingerprint. Until then, a certificate from the new CA would be rejected by stragglers.
3. **Switch issuance to the new CA**, and force immediate renewal everywhere rather than waiting for half-life: the old CA's key is compromised, so every certificate it signed should go. Done when the "issuer of current certificate" metric shows the new CA for all services.
4. **Remove the old CA from the bundle.** From now on, anything the attacker minted with the old key is rejected at the next handshake. Done when every service reports the bundle without it.
5. **Recycle connections** (restart, or wait out the maximum connection lifetime) so no connection established with an old certificate survives.
6. **Investigate**: search logs for unexpected client identities or unusual callers during the exposure window, and find out how the backup was readable.

Steps 2 and 4 are where outages happen if you rush; step 3 is where the compromise lingers if you're slow. Rehearsing this plan in a test environment before you need it tells you how long each step really takes.
