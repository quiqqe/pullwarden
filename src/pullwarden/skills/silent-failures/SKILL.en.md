---
name: silent-failures
description: Errors swallowed silently, such as empty catch blocks, ignored return codes and errors replaced with a default. For review.
---
Look for places where a failure will not reach a person or the calling code:
- catch/except with no action or only a log entry, after which the code goes on as if nothing happened;
- catching too broad an exception (Exception, Throwable) where one specific exception is expected;
- the result of an operation is not checked: save()/update() returned false, an HTTP response is not 2xx, a command did not return 0;
- an error is replaced with a default value (0, empty array, null), so the caller cannot tell "no data" from "broken";
- retries without a limit and without recording the reason; timeouts without handling;
- counters and reports that count attempts instead of successes.

For each finding say: which failure is swallowed, what the user or the next step will see, how to make the failure visible
(rethrow, return an error, log with context and stop).
