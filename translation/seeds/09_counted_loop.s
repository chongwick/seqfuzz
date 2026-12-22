.text
.global _start
_start:
    adr x28, scratch
    mov x27, #7
    mov x20, #0
    mov x21, #12
    mov x22, #1
.Lsum_head:
    cmp x20, x21
    b.ge .Lsum_end
    mov x10, #0
    and x11, x10, x27
    ldr x1, [x28, x11, lsl #3]
    mov x2, #1
    add x3, x1, x2
    mov x10, #0
    and x11, x10, x27
    str x3, [x28, x11, lsl #3]
    mov x10, #1
    and x11, x10, x27
    ldr x4, [x28, x11, lsl #3]
    add x5, x4, x3
    mov x10, #1
    and x11, x10, x27
    str x5, [x28, x11, lsl #3]
    add x20, x20, x22
    b .Lsum_head
.Lsum_end:
    mov x10, #1
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    mov x9, #255
    and x0, x12, x9
    mov x8, #93
    svc #0
.section .bss
.balign 8
scratch:
.skip 64
