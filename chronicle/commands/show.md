---
description: Show the AI conversation that led to a specific commit
---

Show the chronicle note (AI conversation transcript) attached to a git commit.

If the user provided a commit SHA or ref in `$ARGUMENTS`, use that. Otherwise default to HEAD.

Run:
```bash
git notes --ref=refs/notes/commits show $ARGUMENTS
```

If no note exists, tell the user this commit doesn't have a chronicle note attached. Suggest they check if chronicle was active when the commit was made.

If the note exists, display it clearly. Don't summarize or reformat — show the full note as-is.
