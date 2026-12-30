"The chart would scan a year of orders on every load: millions of rows, most of whose columns it doesn't need. On the primary, that scan competes with checkout for CPU and memory, evicts the cached pages customer requests rely on, and holds a snapshot open that blocks cleanup on every table while it runs. If several people open the admin panel at once, customers feel it.

Since an hourly refresh is fine, let's compute it once an hour instead of on every page view: a scheduled job runs the query against the read replica and stores the twelve-month summary (a few hundred rows) in a small table or the cache. The chart reads that summary in a millisecond. If we later need more analytics, we copy orders into a column store and point all dashboards there."

The key moves: get the scan off the primary (replica or warehouse), and run it once per refresh period rather than once per viewer (a precomputed summary, like a materialized view refreshed on a schedule).
