---
description: Search AI conversations across your git history
---

Search through all chronicle notes in the repository for a keyword or phrase.

The user's search query is in `$ARGUMENTS`.

Run:
```bash
git log --all --show-notes=refs/notes/commits --grep="$ARGUMENTS" --notes=refs/notes/commits --oneline
```

If that returns no results, try searching within the notes content directly:
```bash
git notes --ref=refs/notes/commits list | while read note_hash commit_hash; do
  content=$(git cat-file -p "$note_hash")
  if echo "$content" | grep -qi "$ARGUMENTS"; then
    subject=$(git log -1 --format='%h %s (%ar)' "$commit_hash")
    echo "── $subject"
    echo "$content" | grep -i -C 1 "$ARGUMENTS"
    echo ""
  fi
done
```

Show matching commits with the relevant conversation excerpts. Highlight which part of the conversation matched.
