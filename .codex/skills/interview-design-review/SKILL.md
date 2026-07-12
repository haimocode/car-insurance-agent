---
name: interview-design-review
description: Use when working on the car-insurance-agent interview project for any project design, architecture decision, optimization, refactor, feature implementation, bug fix, or code modification. Must launch an independent subagent review before implementation begins when subagent tools are available, evaluate why the design is reasonable, benefits, tradeoffs versus alternatives, and likely interviewer questions, then update the project interview questions markdown document before the final response.
---

# Interview Design Review

## Core Rule

For `D:\car-insurance-agent`, apply this workflow whenever making or proposing design, optimization, or code changes. Do not treat implementation as complete until the subagent review has been considered and the interview-review document is updated.

Use the project document:

```text
D:\car-insurance-agent\docs\interview-design-review.md
```

If the document does not exist, create it from `references/interview-doc-template.md`.

All project review documentation must be written in Simplified Chinese. Keep necessary technical terms such as LLM, ReAct, JSON schema, Redis, Milvus, and quote_id when they are clearer as terms, but write explanations, tradeoffs, interviewer questions, and answers in Chinese.

## Workflow

1. Read the relevant project context first: current task, touched files, README/design docs, existing implementation, and prior entries in `docs/interview-design-review.md`.
2. Before implementation begins, start a subagent for independent review when multi-agent tools are available. Give it only task-local context and ask it to:
   - assess whether the planned/current design is reasonable;
   - explain why this design exists;
   - compare at least two alternatives;
   - identify benefits, risks, edge cases, and missing validation;
   - list likely interviewer questions and follow-up questions;
   - suggest document changes.
3. If no subagent tool is available, explicitly tell the user that the mandatory subagent step cannot be fully satisfied and ask whether to continue with self-review. If the user approves, do the same review yourself and mark the entry `Reviewer: self-review; subagent unavailable; user approved fallback`.
4. Validate with the smallest meaningful tests for the change. Include command outputs or summarized results in the document.
5. Update `docs/interview-design-review.md` with a dated entry before final response. Keep entries concise but interview-useful.

Hard checklist before final response:

- Subagent launched before implementation, or user-approved fallback recorded.
- Subagent/self-review summary incorporated.
- Validation result recorded.
- `docs/interview-design-review.md` updated for implemented changes and proposed design/optimization decisions.
- The document entry is written in Simplified Chinese.

## Subagent Prompt Shape

Use a prompt like this, adapting details to the current task:

```text
Project: D:\car-insurance-agent
Task: <current user request>
Context files: <files/docs already identified>

Review this change from an agent development engineer interview perspective.
Evaluate:
1. Is the design reasonable and why?
2. What benefits does it bring?
3. What alternatives could be used, and why is this choice preferable or not?
4. What risks, edge cases, or missing tests should be considered?
5. What might an interviewer ask, and what follow-up questions might they ask?
6. What should be added to docs/interview-design-review.md?

Do not modify files. Return concrete findings and concise document-ready bullets.
```

## Document Entry Requirements

Each entry must include:

- Date/time and task title, written in Chinese.
- Files/areas touched or evaluated.
- Final design decision.
- Why this design.
- Benefits.
- Alternatives considered.
- Risks and mitigations.
- Validation performed.
- Interviewer questions.
- Follow-up questions.
- Subagent review summary or self-review note.

Read `references/interview-doc-template.md` when creating or repairing the document structure.

## Final Response

Mention that the interview review document was updated and summarize the most important validation result. If subagent review was not possible, say so plainly.
