-------------------------------- MODULE Policy --------------------------------
(* Policies (src/aether/warden.py). An intruder may rewrite the policy file, or change the running guest, at any
   moment, but cannot rewrite the ledger unnoticed. The control plane may stop between the two writes. *)
EXTENDS Naturals
CONSTANTS Strict, Loose, ChecksLedger
VARIABLES recorded, file, writing, guest, obeys

vars == <<recorded, file, writing, guest, obeys>>
Policies == {Strict, Loose}

Init == recorded = Strict /\ file = Strict /\ writing = FALSE /\ guest = "stopped" /\ obeys = TRUE

Record(p) == ~writing /\ recorded' = p /\ writing' = TRUE /\ UNCHANGED <<file, guest, obeys>>
Write     == writing /\ file' = recorded /\ writing' = FALSE /\ UNCHANGED <<recorded, guest, obeys>>
Stop      == writing /\ writing' = FALSE /\ UNCHANGED <<recorded, file, guest, obeys>>   \* the control plane died
Tamper(p) == file' = p /\ UNCHANGED <<recorded, writing, guest, obeys>>

Accepts(wellBehaved) == /\ ChecksLedger => file = recorded
                        /\ file = Strict => wellBehaved
Start(good) == /\ guest # "running" /\ ~writing /\ Accepts(good) /\ guest' = "running" /\ obeys' = good
               /\ UNCHANGED <<recorded, file, writing>>
Misbehave == guest = "running" /\ obeys /\ obeys' = FALSE /\ UNCHANGED <<recorded, file, writing, guest>>
Look      == /\ guest = "running" /\ ~writing /\ ~Accepts(obeys) /\ guest' = "paused"
             /\ UNCHANGED <<recorded, file, writing, obeys>>

Next == Write \/ Stop \/ Misbehave \/ Look \/ (\E p \in Policies : Record(p) \/ Tamper(p))
        \/ (\E good \in BOOLEAN : Start(good))
Spec == Init /\ [][Next]_vars /\ WF_vars(Look) /\ WF_vars(Write)

\* No start may ever break the policy that was recorded.
StartsObey == [][(guest # "running" /\ guest' = "running") => (recorded = Strict => obeys')]_vars
\* A guest that keeps breaking it does not keep running.
Caught == [](([](recorded = Strict /\ ~obeys /\ ~writing)) => <>(guest # "running"))
=============================================================================
