| Case | Checkout sees | Charged? |
|---|---|---|
| 1. Request dropped | timeout | no |
| 2. Response lost | timeout | yes |
| 3. Long pause | timeout | yes, after the checkout gave up |
| 4. Declined | a definite answer | no |

Cases 1, 2 and 3 look **the same** to the checkout service, yet in two of them the customer was charged. The only safe reading of a timeout is "unknown".

What to do: send every payment request with an **idempotency key** created when the customer clicked "Pay" (for example the order id), and have the payment service store it under a unique constraint with the result. After a timeout, retry with the same key. In case 1 the retry charges the card for the first time. In cases 2 and 3 the payment service finds the key and returns the stored result instead of charging again. (In case 3 the retry might even arrive while the first attempt is still running, so the unique constraint has to be checked inside the same transaction as the charge.)

Case 4 is the easy one: a definite failure, no retry needed. Don't retry business errors; retry only "unknown" outcomes and transient errors.
