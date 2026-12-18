---
id: A11Y/NFR-02
type: non-functional-requirement
title: Cancel the registration after ten minutes without input
owner: governance
exists because of:
  - "[[A11Y/SR-04]]"
implements:
  - "[[A11Y/SR-04#^ac-1|AC1 of A11Y/SR-04]]"
in conflict with:
  - "[[A11Y/NFR-01]]"
---

# Cancel the registration after ten minutes without input

The system must cancel a registration and delete all input when there is no input for ten minutes.

## Conflict

People who work with a screen reader or only with the keyboard may need longer for the form. A fixed time limit without extension can exclude them from the registration that NFR-01 ensures for them.

## Acceptance criteria

- AC1: When there is no input for ten minutes, the system cancels the registration and deletes all input. ^ac-1
