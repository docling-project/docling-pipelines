# Tasks

## 1. Candidate Record
- [ ] 1.1 Document the candidate record schema and field rules (see design.md Interfaces).
- [ ] 1.2 Document the status rules: `unverified`, `verified`, `deferred`, `selected`.

## 2. Selection Rubric
- [ ] 2.1 Document the scoring scales and deterministic tie-break order.
- [ ] 2.2 Document the maximum selection of 2 and the empty-selection outcome.

## 3. Scope Guard
- [ ] 3.1 Document the rule that scope-changing candidates are `deferred` and never selected.
- [ ] 3.2 Record the out-of-scope list from proposal.md in the backlog header.

## 4. Validation
- [ ] 4.1 Run `openspec validate goal-8ecdaa35-2454-4a4e-ac9a-2884a06c6032 --strict` and confirm zero errors and zero requirement-length warnings.
- [ ] 4.2 Confirm no files were added outside `openspec/` and no dependencies were introduced.
