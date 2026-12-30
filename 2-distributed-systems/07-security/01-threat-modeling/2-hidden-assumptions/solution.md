| Assumption | If it's false | A second layer |
|---|---|---|
| "The network is private, so internal calls don't need authentication." | One compromised container, laptop on the VPN, or SSRF bug can call every internal endpoint as if it were trusted. | Authenticate service-to-service calls ([mutual TLS](info:mtls) or tokens) and authorize per caller. |
| "Only our frontend calls the API, and it hides admin buttons." | Anyone can call the API directly with `curl`; hidden buttons stop no one. | Authorization checks on the server for every endpoint and object. |
| "Job ids are UUIDs, so nobody can guess them." | Ids leak in emails, logs, screenshots and `Referer` headers; once known, they work for anyone. | An ownership check in every query, so a known id is still useless to the wrong user. |

The pattern: each assumption is a single control. Assume breach means asking what still protects you when that one control is gone.
