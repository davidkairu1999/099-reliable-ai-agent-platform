# Learn by interrupting one command

A checkpoint is a record of what finished. An attempt is a charged try, even when inference fails. An approval is permission for one proposed change at a particular revision. A receipt is evidence of the result that actually committed.

Read planner.py and llm.py for proposal selection, engine.py for authority, __main__.py for the operator boundary and evaluation.py for the restart drill. Compare the generated pair with the independently checked pair. Then inspect tests/test_engine.py.

* Predict what happens when two pending changes reference the same revision. Approve and execute one, then review the other.
* Inspect a run after the first advance from ready. Predict whether a later cancellation can erase its effect. Restart and inspect the final answer.
* Debug the trigger-induced receipt failure in test_failed_effect_transaction_rolls_back_and_stops. Check revision and attempts before permitting another operation.
* Explain in an interview why schema-constrained output cannot grant authority. Which transaction protects the receipt? What evidence is missing after an unknown outcome? How would the answer change for a remote side effect?

**Reserved independent challenge:** Add a versioned approval-policy migration with explicit pending-run revalidation and paired evaluation.

Documentation review, personal walkthrough and independent implementation are pending.
