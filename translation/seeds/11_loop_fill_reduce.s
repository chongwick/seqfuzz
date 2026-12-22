.text
.global _start
_start:
    adr x28, scratch
    adr x26, state
    mov x25, #15
    mov x27, #7
    mov x20, #0
    mov x21, #16
    mov x22, #1
.Lfill_head:
    cmp x20, x21
    b.ge .Lfill_end
    mov x10, #0
    and x11, x10, x27
    ldr x1, [x26, x11, lsl #3]
    and x5, x1, x25
    mul x2, x1, x1
    mov x3, #3
    add x4, x2, x3
    str x4, [x28, x5, lsl #3]
    mov x6, #1
    add x7, x1, x6
    str x7, [x26, x11, lsl #3]
    add x20, x20, x22
    b .Lfill_head
.Lfill_end:
    mov x15, #0
    and x16, x15, x27
    str x15, [x26, x16, lsl #3]
    mov x20, #0
    mov x21, #16
    mov x22, #1
.Lreduce_head:
    cmp x20, x21
    b.ge .Lreduce_end
    mov x10, #0
    and x11, x10, x27
    ldr x1, [x26, x11, lsl #3]
    and x5, x1, x25
    ldr x2, [x28, x5, lsl #3]
    mov x12, #1
    and x13, x12, x27
    ldr x3, [x26, x13, lsl #3]
    eor x4, x3, x2
    add x6, x4, x1
    str x6, [x26, x13, lsl #3]
    mov x7, #1
    add x14, x1, x7
    str x14, [x26, x11, lsl #3]
    add x20, x20, x22
    b .Lreduce_head
.Lreduce_end:
    mov x17, #1
    and x18, x17, x27
    ldr x19, [x26, x18, lsl #3]
    mov x9, #255
    and x0, x19, x9
    mov x8, #93
    svc #0
.section .bss
.balign 8
scratch:
.skip 128
state:
.skip 64
