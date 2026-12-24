-------------------------------- MODULE Jobs --------------------------------
(* The job queue in src/aether/jobs.py: claim, renew, complete, fail, release, and leases that run out.
   A worker that lost its lease may still be running and may answer late. Each action is one transaction. *)
EXTENDS Naturals, FiniteSets
CONSTANTS Workers, MaxAttempts, CheckLease
VARIABLES status, lease, attempts, tokens, held, finishes, finisher

vars == <<status, lease, attempts, tokens, held, finishes, finisher>>
Finished == {"completed", "failed", "cancelled"}

Init == /\ status = "queued" /\ lease = 0 /\ attempts = 0 /\ tokens = 0
        /\ held = [w \in Workers |-> 0] /\ finishes = 0 /\ finisher = 0

Claim(w) == /\ status = "queued" /\ held[w] = 0 /\ attempts < MaxAttempts
            /\ status' = "running" /\ attempts' = attempts + 1
            /\ tokens' = tokens + 1 /\ lease' = tokens' /\ held' = [held EXCEPT ![w] = tokens']
            /\ UNCHANGED <<finishes, finisher>>

\* The worker stopped renewing: it crashed, hung, or the computer slept.
Expire == /\ status = "running" /\ lease' = 0
          /\ status' = IF attempts >= MaxAttempts THEN "failed" ELSE "queued"
          /\ finishes' = finishes + (IF attempts >= MaxAttempts THEN 1 ELSE 0)
          /\ UNCHANGED <<attempts, tokens, held, finisher>>

MayAct(w) == held[w] # 0 /\ (CheckLease => status = "running" /\ lease = held[w])

Complete(w) == /\ MayAct(w) /\ status' = "completed" /\ lease' = 0
               /\ finishes' = finishes + 1 /\ finisher' = held[w]
               /\ held' = [held EXCEPT ![w] = 0] /\ UNCHANGED <<attempts, tokens>>

Fail(w) == /\ MayAct(w) /\ lease' = 0
           /\ status' = IF attempts >= MaxAttempts THEN "failed" ELSE "queued"
           /\ finishes' = finishes + (IF attempts >= MaxAttempts THEN 1 ELSE 0)
           /\ held' = [held EXCEPT ![w] = 0] /\ UNCHANGED <<attempts, tokens, finisher>>

GiveUp(w) == /\ held[w] # 0 /\ lease # held[w]     \* told that the lease is gone, or crashed
             /\ held' = [held EXCEPT ![w] = 0]
             /\ UNCHANGED <<status, lease, attempts, tokens, finishes, finisher>>

Cancel == /\ status = "queued" /\ status' = "cancelled" /\ finishes' = finishes + 1
          /\ UNCHANGED <<lease, attempts, tokens, held, finisher>>

Next == Expire \/ Cancel \/ \E w \in Workers : Claim(w) \/ Complete(w) \/ Fail(w) \/ GiveUp(w)
Spec == Init /\ [][Next]_vars /\ WF_vars(Expire)
             /\ \A w \in Workers : WF_vars(Claim(w)) /\ WF_vars(GiveUp(w))

FinishesOnce == finishes <= 1
OnlyTheHolderCompletes == status = "completed" => finisher = tokens
OneHolder == status = "running" => Cardinality({w \in Workers : held[w] = lease}) <= 1
Bounded == attempts <= MaxAttempts
Ends == <>(status \in Finished)
FinishedIsFinal == [][(status \in Finished) => (status' = status)]_vars
=============================================================================
