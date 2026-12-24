.section .text.boot, "ax"
.global _start
_start:
    msr daifset, #15
    mrs x0, mpidr_el1            // only the first core runs
    and x0, x0, #0xff
    cbnz x0, 9f
    mrs x0, CurrentEL
    cmp x0, #(1 << 2)
    b.ne 9f                      // this kernel runs at EL1
    ldr x0, =__stack_top
    mov sp, x0
    ldr x0, =__bss_start
    ldr x1, =__bss_end
1:  cmp x0, x1
    b.hs 2f
    stp xzr, xzr, [x0], #16
    b 1b
2:  ldr x0, =vectors
    msr vbar_el1, x0
    bl kernel_main               // returns the first context
    b restore
9:  wfe
    b 9b

.global secondary
secondary:                       // x0 = the top of this core's stack
    msr daifset, #15
    mov sp, x0
    ldr x0, =vectors
    msr vbar_el1, x0
    bl secondary_main
    b restore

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
    ENTRY user_sync
    ENTRY user_irq
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad
    ENTRY bad

.macro SAVE
    stp x0, x1, [sp, #-16]!
    mrs x0, tpidr_el1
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
    mrs x2, sp_el0
    stp x30, x2, [x0, #240]
    mrs x2, elr_el1
    mrs x3, spsr_el1
    stp x2, x3, [x0, #256]
.endm
user_sync:
    SAVE
    mrs x0, esr_el1
    mrs x1, far_el1
    bl on_sync
    b restore
user_irq:
    SAVE
    bl on_irq
    b restore
bad:
    mrs x0, esr_el1
    mrs x1, elr_el1
    mrs x2, far_el1
    b on_kernel_fault

restore:                         // x0 = context to resume
    msr tpidr_el1, x0
    ldp x2, x3, [x0, #256]
    msr elr_el1, x2
    msr spsr_el1, x3
    ldp x30, x2, [x0, #240]
    msr sp_el0, x2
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
