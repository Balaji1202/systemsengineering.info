1. **Yes.** A policy question with no personal data. The key is the normalized question, the locale and the versions of the articles the answer used.
2. **No.** It needed the order tool and depends on the customer and the moment. Anything personalized is never cached.
3. **Yes, same entry as 1.** Normalization (lowercase, strip punctuation and extra spaces) makes it the same key.
4. **Not from the semantic entry.** "Gift" and "gift card" are close in embedding space but have different answers. An exact-match cache misses and the bot answers normally. This is the failure that makes semantic caching risky.
5. **Yes, but not from the answer cache.** The pinned incident answer is returned by the classifier for matching questions, with no model call. It overrides cached answers while the incident lasts.
6. **No hit on 1's entry.** The key includes the locale, and the German answer must come from the German article. It gets its own cache entry after the first time someone asks.

If article `returns-window` is republished, the entries for 1, 3 and 6 stop matching, because the key includes the article version, and the next question generates a fresh answer.
