.section .text.boot, "ax"
.global _start
_start:
    msr daifset, #15
    mrs x0, mpidr_el1            // one core runs; the others wait
    and x0, x0, #0xff
    cbnz x0, 9f
    mrs x0, CurrentEL
    cmp x0, #(2 << 2)
    b.ne 9f                      // this program needs the hypervisor level, EL2
    ldr x0, =__stack_top
    mov sp, x0
    ldr x0, =__bss_start
    ldr x1, =__bss_end
1:  cmp x0, x1
    b.hs 2f
    stp xzr, xzr, [x0], #16
    b 1b
2:  ldr x0, =vectors
    msr vbar_el2, x0
    bl lattice_main              // returns the first machine's registers
    b restore
9:  wfe
    b 9b

.section .text, "ax"
.macro ENTRY target
    .balign 128
    b \target
.endm
.balign 2048
vectors:
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY guest_sync
    ENTRY guest_irq
    ENTRY bad
    ENTRY guest_error
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad

.macro SAVE
    stp x0, x1, [sp, #-16]!
    mrs x0, tpidr_el2
    stp x2, x3, [x0, #16]
    stp x4, x5, [x0, #32]
    stp x6, x7, [x0, #48]
    stp x8, x9, [x0, #64]
    stp x10, x11, [x0, #80]
    stp x12, x13, [x0, #96]
    stp x14, x15, [x0, #112]
    stp x16, x17, [x0, #128]
    stp x18, x19, [x0, #144]
    stp x20, x21, [x0, #160]
    stp x22, x23, [x0, #176]
    stp x24, x25, [x0, #192]
    stp x26, x27, [x0, #208]
    stp x28, x29, [x0, #224]
    ldp x2, x3, [sp], #16
    stp x2, x3, [x0]
    mrs x2, elr_el2
    mrs x3, spsr_el2
    stp x30, x2, [x0, #240]
    str x3, [x0, #256]
.endm
guest_sync:
    SAVE
    mrs x0, esr_el2
    mrs x1, far_el2
    mrs x2, hpfar_el2
    bl on_exit
    b restore
guest_irq:
    SAVE
    bl on_irq
    b restore
guest_error:
    SAVE
    mrs x0, esr_el2
    bl on_error
    b restore
bad:
    mrs x0, esr_el2
    mrs x1, elr_el2
    mrs x2, far_el2
    b on_own_fault

restore:                         // x0 = registers of the machine to run
    msr tpidr_el2, x0
    ldp x30, x2, [x0, #240]
    ldr x3, [x0, #256]
    msr elr_el2, x2
    msr spsr_el2, x3
    ldp x2, x3, [x0, #16]
    ldp x4, x5, [x0, #32]
    ldp x6, x7, [x0, #48]
    ldp x8, x9, [x0, #64]
    ldp x10, x11, [x0, #80]
    ldp x12, x13, [x0, #96]
    ldp x14, x15, [x0, #112]
    ldp x16, x17, [x0, #128]
    ldp x18, x19, [x0, #144]
    ldp x20, x21, [x0, #160]
    ldp x22, x23, [x0, #176]
    ldp x24, x25, [x0, #192]
    ldp x26, x27, [x0, #208]
    ldp x28, x29, [x0, #224]
    ldp x0, x1, [x0]
    eret

// The code here uses no floating point, so a machine's vector registers change only at a switch.
.arch_extension fp
.arch_extension simd
.global save_vectors
save_vectors:
    stp q0, q1, [x0, #0]
    stp q2, q3, [x0, #32]
    stp q4, q5, [x0, #64]
    stp q6, q7, [x0, #96]
    stp q8, q9, [x0, #128]
    stp q10, q11, [x0, #160]
    stp q12, q13, [x0, #192]
    stp q14, q15, [x0, #224]
    stp q16, q17, [x0, #256]
    stp q18, q19, [x0, #288]
    stp q20, q21, [x0, #320]
    stp q22, q23, [x0, #352]
    stp q24, q25, [x0, #384]
    stp q26, q27, [x0, #416]
    stp q28, q29, [x0, #448]
    stp q30, q31, [x0, #480]
    mrs x1, fpsr
    mrs x2, fpcr
    str x1, [x0, #512]
    str x2, [x0, #520]
    ret
.global load_vectors
load_vectors:
    ldp q0, q1, [x0, #0]
    ldp q2, q3, [x0, #32]
    ldp q4, q5, [x0, #64]
    ldp q6, q7, [x0, #96]
    ldp q8, q9, [x0, #128]
    ldp q10, q11, [x0, #160]
    ldp q12, q13, [x0, #192]
    ldp q14, q15, [x0, #224]
    ldp q16, q17, [x0, #256]
    ldp q18, q19, [x0, #288]
    ldp q20, q21, [x0, #320]
    ldp q22, q23, [x0, #352]
    ldp q24, q25, [x0, #384]
    ldp q26, q27, [x0, #416]
    ldp q28, q29, [x0, #448]
    ldp q30, q31, [x0, #480]
    ldr x1, [x0, #512]
    ldr x2, [x0, #520]
    msr fpsr, x1
    msr fpcr, x2
    ret
