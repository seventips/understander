---
id: A11Y/ADR-01
type: architecture-decision-record
title: Native HTML form elements in the registration
owner: engineering
exists because of:
  - "[[A11Y/FR-01]]"
  - "[[A11Y/FR-02]]"
---

# Native HTML form elements in the registration

## Context

Screen readers and keyboard operation require that every element passes its role, its state and its label to the assistive technology.

## Decision

The registration uses only native HTML form elements such as `input`, `select` and `button`. Custom components that rebuild such elements are not allowed in the registration.

## Rationale

Native elements pass role, state and label to the assistive technology without additional code and can be operated with the keyboard without adaptation.
