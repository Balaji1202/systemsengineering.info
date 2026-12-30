importance: 4

---

# Profile again after the fix

Start `Search` with all four fixes (`-Dfixes=compile,match,sortkey,builder`), warm it up, and record 10 seconds with `settings=profile` under the same load as in the article. Then run `jfr view hot-methods` and `ProfileByLine`.

1. What is hot now? Is there an obvious next fix in the handler?
2. Compare the number of execution samples with the 3,998 of the first recording. The service now handles over ten times as many requests per second. What does the sample count tell you?
3. Before changing code on the strength of a single line in the profile, how would you check it?
