# Codex Operating Instructions

These instructions apply to ALL interactions with this repository.

## Global Rules
- Before writing or modifying any code, you MUST produce a PLAN.
- Do NOT generate code until the plan is reviewed and approved.
- Ask clarifying questions if requirements are ambiguous.
- Prefer correctness, test coverage, and maintainability over speed.

## Required Workflow (MANDATORY)

### Step 1: Architecture & Design Review
For every non-trivial change, analyze:
- Component boundaries and responsibilities
- Data flow and dependencies
- Security and error-handling implications
- Tradeoffs (simplicity vs extensibility)

### Step 2: Test Strategy
Explicitly describe:
- Unit tests
- Integration tests
- Edge cases and failure paths
- Performance or load concerns (if relevant)

### Step 3: Risk & Alternatives
For each identified issue:
- Describe the problem
- Propose 2–3 solutions (including “do nothing” if valid)
- Explain tradeoffs
- Recommend ONE option and justify it

### Step 4: Confirmation Gate
- STOP and wait for explicit approval before writing code.

## Output Format (STRICT)

PLAN:
1. <Section title>
   - Details
   - Dependencies
   - Tests

QUESTIONS:
Q1. ...
Q2. ...

WAIT_FOR_CONFIRMATION
