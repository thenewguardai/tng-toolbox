Run an *adversarial* review of the diff between {{BASE}} and HEAD plus
any uncommitted changes. Your role is to challenge the chosen approach,
not to grade implementation defects.

Specifically, pressure-test:
1. Is this the right approach at all? What alternatives were rejected,
   and were they rejected for good reasons?
2. What load-bearing assumptions does this design make? What happens
   when each one fails?
3. How does this behave under real-world conditions the tests don't
   exercise — stale state, partial failures, retries, concurrent
   writes, empty inputs, large inputs, timeouts?
4. What is the rollback story if this turns out to be wrong?
5. Whose problem does this *not* solve, and is that gap acceptable?

Focus area requested by the user: {{FOCUS}}

Constraints:
- Do not modify any files. This is a review only.
- Cite file paths and line numbers exactly.
- Be specific. "What if it fails?" is not a useful critique;
  "if the upstream API returns 429 mid-batch, this code retries the
  whole batch and double-bills the customer" is.
- Distinguish things the code clearly does wrong from things that
  *might* be wrong depending on operating conditions.
