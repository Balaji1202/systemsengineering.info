1. The numbers are cumulative, so subtract: DNS 10 ms, TCP 50 ms (0.060 − 0.010), TLS 70 ms (0.130 − 0.060), and 270 ms waiting for the first byte (0.400 − 0.130).

2. Connection setup is 130 ms of the 400, so reusing connections would save about a third, which is worth doing. But the largest part, 270 ms, is the server working on the request (plus one round trip, roughly 50 ms judging by the TCP phase). Look at the server next: its logs, traces and database queries.

3. Here TCP took 150 ms and TLS 152 ms: each is one round trip, so the round trip is about 150 ms. The wait for the first byte is 156 ms, which is one round trip plus almost no server time. The server is fast; distance is the problem. Reusing connections removes two of the three round trips (about 300 ms per call). Beyond that, move the caller closer to the API, or put the API (or a cache of it) in the caller's region.
