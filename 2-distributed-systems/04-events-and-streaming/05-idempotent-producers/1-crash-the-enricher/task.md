importance: 5

---

# Crash the enricher

Turn the consume-transform-produce loop from the article into a complete program and reproduce the measurement:

1. Write 1,000 records to an input topic with one partition.
2. Run the loop with batches of 100 and a simulated crash after 450 output records, then a fresh run that finishes the topic. Do it once **without** transactions (send, flush, then `commitSync` the input offsets) and once **with** them.
3. Count what a `read_committed` reader sees in the output topic each time: total records and distinct records.

Use a fresh output topic for each run.
