---
id: A11Y/SPEC-02
type: specification
title: Error messages in the registration form
owner: engineering
describes solution for:
  - "[[A11Y/FR-01]]"
constrained by:
  - "[[A11Y/ADR-01]]"
---

# Error messages in the registration form

## Validation

The system validates a field as soon as the person leaves it, and all fields on submit.

## Display

The error message appears directly below the affected field and is linked to the field. On submit, a list of all errors appears above the form; each entry jumps to the affected field.
