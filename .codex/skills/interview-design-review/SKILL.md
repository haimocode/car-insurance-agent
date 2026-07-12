---
name: interview-design-review
description: Use when working on the car-insurance-agent interview project for any business change, technical or business architecture change, new capability, optimization, refactor, feature implementation, bug fix, or code modification. Require a gpt-5.6-sol planning agent, explicit user approval of the plan, then a gpt-5.5 review agent and a separate gpt-5.5 execution agent before implementation; validate the result and update the interview questions markdown document.
---

# Interview Design Review

## Core Rule

Apply this workflow to every business requirement, technical or business architecture change, new capability, optimization, refactor, feature, bug fix, or code modification in the `car-insurance-agent` workspace.

Do not edit project files, run mutating project commands, install dependencies, change infrastructure, or execute an implementation before a plan has been shown to the user and explicitly approved. Read-only discovery and diagnostics are allowed before approval.

Use `docs/interview-design-review.md`. If it does not exist, create it from `references/interview-doc-template.md`. Write review documentation in Simplified Chinese while retaining useful terms such as LLM, ReAct, JSON schema, Redis, Milvus, and quote_id.

## Mandatory Model Roles

- Planning agent: launch a read-only subagent with `model="gpt-5.6-sol"`. It must produce the implementation plan and must not modify files.
- Review agent: after user approval, launch an independent read-only subagent with `model="gpt-5.5"` to review the approved plan before implementation.
- Execution agent: after review, launch a separate worker with `model="gpt-5.5"` to execute the approved plan. Assign explicit file or module ownership and instruct it not to revert unrelated changes.
- Main agent: coordinate discovery, present the plan, wait for approval, evaluate review findings, inspect worker changes, validate, and update the interview document. Do not silently substitute the main model for a required role.

If a required model or subagent tool is unavailable, stop before that phase, explain the limitation, and ask the user how to proceed. Do not silently downgrade or choose another model.

## Plan Approval Gate

1. Gather only the read-only context needed to understand the request.
2. Launch the planning agent with `model="gpt-5.6-sol"`, the task, and relevant context files.
3. Present a concise plan containing scope, files or areas, implementation steps, risks, and validation.
4. Ask for explicit user approval. A clear response such as “确认” or “按计划执行” counts as approval.
5. Do not start review or implementation until approval is received.
6. If scope or architecture changes materially after approval, generate a revised plan with `gpt-5.6-sol` and obtain approval again.

## Approved-Plan Workflow

1. Launch the independent `gpt-5.5` review agent with the task, relevant context, and approved plan. Ask it to assess reasonableness, benefits, at least two alternatives, risks, edge cases, missing validation, likely interviewer questions, and document changes. It must not modify files.
2. Incorporate review findings. If they materially change scope or architecture, return to the Plan Approval Gate.
3. Launch the separate `gpt-5.5` worker to implement the approved plan. Tell it that it is not alone in the codebase, define ownership, and prohibit reverting unrelated changes.
4. Inspect the worker's changes and validate with the smallest meaningful tests.
5. Update `docs/interview-design-review.md` with a concise dated entry before the final response.

## Review Agent Prompt Shape

```text
Model: gpt-5.5
Project: car-insurance-agent
Task: <current user request>
Approved plan: <user-approved plan>
Context files: <relevant files/docs>

Review reasonableness, benefits, at least two alternatives, risks, edge cases,
missing tests, likely interviewer questions, and document changes.
Do not modify files. Return concrete findings and concise document-ready bullets.
```

## Document Entry Requirements

Each entry must include the date and Chinese title, files or areas changed, approved plan, final design decision, rationale, benefits, alternatives, risks, mitigations, validation, interviewer questions, follow-ups, and planning/review/execution agent model summary.

## Hard Checklist

- `gpt-5.6-sol` planning agent completed.
- User explicitly approved the displayed plan.
- Independent `gpt-5.5` review agent completed before implementation.
- Separate `gpt-5.5` execution agent implemented the approved plan.
- Review findings were incorporated.
- Validation results were recorded.
- `docs/interview-design-review.md` was updated in Simplified Chinese.

## Final Response

Mention the approved plan was executed, the interview review document was updated, and the most important validation result. If any mandatory model role could not run, say so plainly and do not claim the workflow completed.
