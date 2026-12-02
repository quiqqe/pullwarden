---
name: test-quality
description: Whether the tests of a PR cover the new behaviour and are able to fail. For review.
---
For every new or changed behaviour in the PR find the test that checks it. If there is none, it is a finding when the repository
rules require a test.

Check the tests themselves:
- can the test fail: assertTrue(true), comparing a value with itself, a check that is true for any code;
- is the result checked, not only the absence of an exception;
- does the test depend on existing database records, the current date, test order or the network: then it is fragile or false;
- are negative cases and boundaries covered, not only the happy path;
- a test for a bug fix: would it fail on the old code.

Suggest a concrete test: what to prepare, which call, which result to check.
