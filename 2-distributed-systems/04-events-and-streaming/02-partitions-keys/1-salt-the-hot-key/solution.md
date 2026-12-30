Only the key changes:

```java
String key = random.nextDouble() < 0.8
        ? "celebrity#" + random.nextInt(10)           // ten salted keys for one account
        : "user" + random.nextInt(500);
```

A typical run:

```
events per partition: [180, 1637, 724, 1123, 1150, 1186]
```

The busiest partition now holds about 27 percent of the traffic instead of 83 percent. It isn't perfectly even, because ten keys on six partitions don't hash evenly, the same effect as the ten users earlier.

What you gave up: **order across the celebrity's events**. Two posts by the celebrity can now be in different partitions and be processed in either order. Salting is fine for things like counting likes, and wrong for things like "edit post" followed by "delete post".

A consumer that needs one number per account must **combine** the ten partial results: each salted key's count is computed separately, then a second step sums `celebrity#0` to `celebrity#9`. Someone has to know the salting rule, so document it next to the topic.
