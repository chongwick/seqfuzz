.text
.global _start
_start:
    adr x28, scratch
    mov x27, #7
    mov x20, #0
    mov x21, #10
    mov x22, #1
.Lacc_head:
    cmp x20, x21
    b.ge .Lacc_end
    mov x10, #0
    and x11, x10, x27
    ldr x23, [x28, x11, lsl #3]
    mov x10, #1
    and x11, x10, x27
    ldr x24, [x28, x11, lsl #3]
    mov x0, x23
    mov x1, x24
    bl step
    mov x19, x0
    mov x10, #1
    and x11, x10, x27
    str x19, [x28, x11, lsl #3]
    mov x2, #1
    add x3, x23, x2
    mov x10, #0
    and x11, x10, x27
    str x3, [x28, x11, lsl #3]
    mov x4, #100
    cmp x19, x4
    b.gt .Lbig_then
    mov x6, x19
    mov x10, #2
    and x11, x10, x27
    str x6, [x28, x11, lsl #3]
    b .Lbig_end
.Lbig_then:
    sub x5, x19, x4
    mov x10, #1
    and x11, x10, x27
    str x5, [x28, x11, lsl #3]
.Lbig_end:
    add x20, x20, x22
    b .Lacc_head
.Lacc_end:
    mov x10, #1
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    mov x10, #2
    and x11, x10, x27
    ldr x13, [x28, x11, lsl #3]
    add x14, x12, x13
    mov x9, #255
    and x0, x14, x9
    mov x8, #93
    svc #0
step:
    stp x19, x30, [sp, #-16]!
    mov x19, x1
    bl triple
    add x0, x0, x19
    ldp x19, x30, [sp], #16
    ret
triple:
    mov x9, #1
    lsl x10, x0, x9
    add x0, x10, x0
    ret
.section .bss
.balign 8
scratch:
.skip 64
