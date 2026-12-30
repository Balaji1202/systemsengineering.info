importance: 4

---

# A weekly leaderboard

A game records each finished round as a player name and the points scored. A player plays many rounds a week, and their weekly score is the sum.

Write `Leaderboard.java` with Jedis that records these rounds in a sorted set named `board:weekly`:

| Player | Points |
|---|---|
| ada | 120 |
| lin | 300 |
| sam | 90 |
| ada | 250 |
| kim | 40 |

Then print the top three players with their scores, highest first, and sam's position in the ranking (1 for first place).

Use only Redis commands to add up and rank: no maps or sorting in Java.
