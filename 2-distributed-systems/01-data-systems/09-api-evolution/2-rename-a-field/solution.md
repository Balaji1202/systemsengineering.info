**Deploy 1: expand (server).** Responses include both `fullName` and `name` with the same value. Requests accept either; if both are sent, `name` wins. The cache writer stores both fields; the cache reader accepts entries with either (old entries only have `fullName`).

*Before the next step:* deploy 1 is fully rolled out, and at least an hour has passed so every cache entry was written by new code (or flush the cache).

**Deploy 2: migrate (clients).** Web, iOS, and Android read `name`, falling back to `fullName` if missing, and send `name`. Release the apps.

*Before the next step:* metrics show the share of requests from app versions that still read `fullName`. Wait until it's near zero, or until your support policy for old app versions allows forcing an upgrade. Log requests that still *send* `fullName`.

**Deploy 3: contract (server).** Stop sending `fullName` in responses and stop accepting it in requests. Later, remove the fallback code from clients.

Every step can be rolled back on its own: rolling back deploy 3 just brings `fullName` back. The mistake to avoid is combining steps, for example renaming on the server and in the web app in one release: the web app works, and every old mobile app breaks.
