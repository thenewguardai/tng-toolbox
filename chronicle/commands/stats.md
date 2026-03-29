---
description: Show statistics about chronicle coverage in this repository
---

Gather and display statistics about chronicle note coverage in this repository.

Run these commands and compile the results:

```bash
# Total commits in repo
TOTAL=$(git rev-list --count HEAD)

# Commits with chronicle notes
NOTED=$(git notes --ref=refs/notes/commits list 2>/dev/null | wc -l)

# Recent commits with/without notes (last 20)
echo "=== Last 20 commits ==="
git log --oneline -20 | while read sha rest; do
  if git notes --ref=refs/notes/commits show "$sha" >/dev/null 2>&1; then
    echo "📝 $sha $rest"
  else
    echo "   $sha $rest"
  fi
done
```

Present a summary showing:
- Total commits vs commits with chronicle notes (and percentage)
- A list of the last 20 commits, marking which ones have conversations attached (📝) and which don't
- If CHRONICLE_FULL notes exist, mention how many have full transcripts too

Keep the output concise and scannable.
