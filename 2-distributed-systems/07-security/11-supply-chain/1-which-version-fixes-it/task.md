importance: 4

---

# Which version fixes it?

Extend the OSV scanner so that, for each vulnerable artifact, it also prints every version that any of its advisories says is **fixed** (OSV puts them in `affected[].ranges[].events[].fixed`, for the matching package name). Run it on the old project.

Looking at the output, which version of `log4j-core` and of `jackson-databind` would you move to, and why can't the scanner simply tell you?
