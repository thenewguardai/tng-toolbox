Review the diff between {{BASE}} and HEAD plus any uncommitted changes
in the working tree.

Call out, ordered by severity:
1. Correctness bugs and regressions
2. Security issues (injection, auth, secrets, unsafe deserialization)
3. Missing or inadequate tests for the changes
4. Mismatches between the diff and its apparent intent
5. Style or maintainability issues that will bite later

Focus area requested by the user: {{FOCUS}}

Constraints:
- Do not modify any files. This is a review only.
- Cite file paths and line numbers exactly.
- Distinguish observed facts from inferences explicitly.
- If you have nothing to flag, say so plainly — don't pad.
