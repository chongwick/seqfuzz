.text
.global _start
_start:
    adr x28, scratch
    mov x27, #7
    mov x1, #111
    mov x2, #222
    mov x10, #3
    and x11, x10, x27
    str x1, [x28, x11, lsl #3]
    mov x10, #12
    and x11, x10, x27
    str x2, [x28, x11, lsl #3]
    mov x10, #11
    and x11, x10, x27
    ldr x3, [x28, x11, lsl #3]
    mov x10, #4
    and x11, x10, x27
    ldr x4, [x28, x11, lsl #3]
    mov x10, #6
    and x11, x10, x27
    ldr x5, [x28, x11, lsl #3]
    sub x6, x4, x3
    eor x7, x6, x5
    mov x10, #15
    and x11, x10, x27
    str x7, [x28, x11, lsl #3]
    mov x10, #7
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    mov x10, #3
    and x11, x10, x27
    ldr x13, [x28, x11, lsl #3]
    add x14, x12, x13
    mov x9, #255
    and x0, x14, x9
    mov x8, #93
    svc #0
.section .bss
.balign 8
scratch:
.skip 64
