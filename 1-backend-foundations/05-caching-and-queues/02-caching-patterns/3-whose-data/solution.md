The key leaves out the user. The first user to load the English dashboard has their dashboard cached under `dashboard:en`, and for the next five minutes every English-speaking user sees it: their name, their orders, their data. It's a privacy breach, not just a wrong page.

The key must contain every input the value depends on:

```java
String key = "dashboard:" + userId + ":" + lang;
```

Once `render` also reads the layout setting, the layout becomes an input too. Either add it to the key (`dashboard:42:en:compact`) or delete the user's dashboard keys whenever they change the setting. Adding it to the key is safer, because it can't be forgotten in some write path.

A habit that helps: write the cache key from the loader's parameter list, and review any value-building code that reads something not in that list (the current user from a security context, a feature flag, the time of day).
