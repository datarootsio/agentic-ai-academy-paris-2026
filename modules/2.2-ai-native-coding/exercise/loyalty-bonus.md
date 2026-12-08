# Deliver the Saving Streak loyalty bonus

In Saving Streak, customers already earn points when they deposit money. Your team is adding a 10% bonus on a deposit’s base points for every full year that deposit stays in savings.

Before you begin, [run the starter app locally](saving-streak/README.md#run-locally).

## The product question

A €120 deposit reaches its anniversary in the morning. The customer withdraws it that evening, before the overnight payout. Does the customer earn the bonus? What should appear in their history?

Agree with the product owner on how the [existing rules](saving-streak/saving-streak-spec.md) apply, including when a customer withdraws part of a deposit or a deposit is reversed.

## The assignment

Capture the agreed behaviour in a short spec with testable examples, then split the work into tickets. Set up the skills your trainer introduces live and use them throughout the exercise. Decide which work to delegate to subagents.

## Implement and review

Builders implement each ticket test-first. An independent reviewer checks the change against the spec. Resolve any findings before merging.

## The demo

Show a new deposit reaching its first anniversary. Its bonus should appear once in customer history, even if the payout job runs twice. The demo can start with a fresh account. Pick one product decision and trace it through the ticket, test and review that delivered it.
