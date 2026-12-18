---
id: A11Y/SPEC-03
type: specification
title: Time check on submit
owner: engineering
describes solution for:
  - "[[A11Y/FR-04]]"
---

# Time check on submit

## Procedure

When the form loads, the server stores the time. On submit, it compares it with the current time. If less than three seconds lie in between, it rejects the registration. (exists because of:: [[A11Y/FR-04#^dec-1|Decision in FR-04]]) ^dec-1
