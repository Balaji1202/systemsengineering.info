Compare with the budget:

| Slice | Budget | Measured | |
|---|---|---|---|
| Client JavaScript before the request | 30 ms | 120 ms | over |
| API handler | 60 ms | 70 ms | slightly over |
| Transfer | 40 ms | 380 KB uncompressed: on a 10 Mbit/s connection about 300 ms | far over |
| Parse and render | 80 ms | 150 ms | over |

The rest (network to the edge, edge) accounts for the remaining 100 ms or so.

The server isn't the main problem: it's 70 ms out of 750. In order of payoff:

1. **Shrink the response.** Compress it (gzip level 1 typically makes JSON 3 to 5 times smaller) and drop fields the list doesn't show. That attacks both transfer (about 300 ms) and parse time.
2. **Start the request earlier.** Fire the fetch before or in parallel with the bundle (a preload, or a request started by a small inline script), so the 120 ms of JavaScript overlaps with the network.
3. **Render less**: paginate or virtualize the list if it renders hundreds of rows.
4. Then the server: 12 queries for one list smells like N+1; fixing it would bring the handler under budget, but it's the smallest slice.
