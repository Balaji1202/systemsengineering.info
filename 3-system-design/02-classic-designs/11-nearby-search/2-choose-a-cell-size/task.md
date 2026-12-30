importance: 4

---

# Choose a cell size

With the same data and the same 1 km search radius, try cell sizes of 0.25, 0.5, 1, 2 and 5 km. A cell smaller than the radius means you need more than one ring of neighbors: `ring = ceil(radius / cellSize)`, and `(2 × ring + 1)²` cells.

Measure the candidates read per query and the p50 and p95 latency for each size. Which size would you pick, and how would your answer change in a city where 80% of drivers sit in 2% of the area?
