importance: 4

---

# Run your own A/A test

Write a small timing program for `CsvExport.toCsv` (warm up 2 seconds, then print the mean time per call over 5 one-second iterations), and a variant argument `B` that exports 510 orders instead of 500.

Launch it 8 times each for A, A again (A2), and B, interleaved, collecting `label value` lines in a file. Then use `Compare.java` from the article for A against A2 and A against B. Did your machine detect the 2% regression? What's your false-alarm risk?
