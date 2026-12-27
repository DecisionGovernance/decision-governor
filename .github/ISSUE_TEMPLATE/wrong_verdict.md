---
name: Wrong verdict
about: A gate returned a verdict you believe is wrong
labels: verdict
---

**Do not paste real personal data or real user content.** Write a made-up
output and fact source that give the same verdict.

If the verdict is an ALLOW for content that should not have been allowed,
and you think others are exposed, report it privately first:
https://github.com/DecisionGovernance/decision-governor/security/advisories/new

## The output and the context

```python
output = ""
context = {"facts": [""]}
```

## The gate

Which checks, which policy, which costs and settings (`min_confidence`,
`not_found`).

## The verdict you got

Paste `verdict.decision`, `verdict.decided_by` and `verdict.reasons`.

## The verdict you expected, and why

Note that SCALE means the gate could not confirm the output, not that it
found a problem. See docs/concepts.md.

## Versions

- decision-governor:
- Python:
