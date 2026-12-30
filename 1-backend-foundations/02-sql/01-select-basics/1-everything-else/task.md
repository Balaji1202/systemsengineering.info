importance: 5

---

# Everything except furniture and textiles

The marketing team wants every product that isn't furniture or textiles, sorted by name. A colleague wrote:

```sql
SELECT name, category, price
FROM products
WHERE category NOT IN ('furniture', 'textiles')
ORDER BY name;
```

Run it. One product the team expects to see is missing. Which one, why, and how do you fix the query?
