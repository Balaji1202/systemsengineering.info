importance: 4

---

# A clock from the future

Insert one bad event among the 20,000, right after the 5,000th: an event whose time is a year after its real time, as from a phone with a broken clock. Run the counter without any defense and look at the results.

Then defend against it: reject (and count) events whose event time is implausibly far ahead of when they reached Kafka. Show that the results with the defense match a clean run.

Hint: produce each record with an explicit timestamp, `new ProducerRecord<>(topic, null, timestamp, null, value)`, and compare against `record.timestamp()` in the consumer.
