------------------------------- MODULE Replace -------------------------------
(* Promote, rewind and heal (Timelines._swap): the original guest is stopped and a new disk and process take its
   place. The control plane, the new guest, or both may die between any two steps. *)
CONSTANT Recovers   \* whether Timelines.recover puts an interrupted swap right
VARIABLES step, disk, previous, guest, undo, alive

vars == <<step, disk, previous, guest, undo, alive>>

Init == /\ step = "idle" /\ disk = "old" /\ previous = FALSE
        /\ guest = "old" /\ undo = FALSE /\ alive = TRUE

Go(from, to) == alive /\ step = from /\ step' = to /\ UNCHANGED alive

SaveUndo  == Go("idle", "saved")   /\ undo' = TRUE  /\ UNCHANGED <<disk, previous, guest>>
Quit      == Go("saved", "quit")   /\ guest' = "stopped" /\ UNCHANGED <<disk, previous, undo>>
MoveAside == Go("quit", "moved")   /\ disk' = "none" /\ previous' = TRUE /\ UNCHANGED <<guest, undo>>
NewDisk   == Go("moved", "made")   /\ disk' = "new"  /\ UNCHANGED <<previous, guest, undo>>
Resume    == Go("made", "resumed") /\ guest' = "new" /\ UNCHANGED <<disk, previous, undo>>
Refused   == /\ \/ Go("moved", "failed") \/ Go("made", "failed")
             /\ disk' = "old" /\ previous' = FALSE /\ UNCHANGED <<guest, undo>>
Tidy      == Go("resumed", "done") /\ previous' = FALSE /\ UNCHANGED <<disk, guest, undo>>

Crash == /\ alive /\ alive' = FALSE /\ step' = "idle" /\ UNCHANGED <<disk, previous, guest, undo>>
GuestDies == /\ guest \in {"old", "new"} /\ guest' = "stopped" /\ UNCHANGED <<step, disk, previous, undo, alive>>
Restart == /\ ~alive /\ alive' = TRUE /\ step' = "after restart"
           /\ IF Recovers /\ previous
              THEN /\ previous' = FALSE /\ disk' = IF disk = "none" THEN "old" ELSE disk
              ELSE UNCHANGED <<disk, previous>>
           /\ UNCHANGED <<guest, undo>>

Next == SaveUndo \/ Quit \/ MoveAside \/ NewDisk \/ Resume \/ Refused \/ Tidy \/ Crash \/ GuestDies \/ Restart
Spec == Init /\ [][Next]_vars

\* The old state can always be reached: it is running, on a disk, set aside, or in the undo checkpoint.
NothingLost == guest = "old" \/ disk = "old" \/ previous \/ undo
RunsOnItsOwnDisk == (guest = "old" => disk = "old") /\ (guest = "new" => disk = "new")
UsableAfterRestart == step = "after restart" => disk # "none"
=============================================================================
