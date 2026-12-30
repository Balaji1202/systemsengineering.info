importance: 5

---

# Read the plan

A pull request changes a Postgres instance's `identifier` (its name) and its `instance_class` (its size). The plan's summary line says `2 to add, 1 to change, 1 to destroy`, and for `aws_db_instance.main` it shows `-/+` with `identifier` marked "forces replacement".

1. What will happen to the data in the database if this is applied?
2. Which of the two changes caused that, and which one alone would have been fine?
3. What would you ask for before approving?
