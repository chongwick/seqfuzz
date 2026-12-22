.text
.global _start
_start:
    adr x28, scratch
    mov x27, #7
    mov x1, #42
    mov x2, #42
    mov x3, #17
    cmp x1, x2
    b.eq .La_then
    mov x4, #99
    mov x10, #0
    and x11, x10, x27
    str x4, [x28, x11, lsl #3]
    b .La_end
.La_then:
    mov x4, #11
    mov x10, #0
    and x11, x10, x27
    str x4, [x28, x11, lsl #3]
.La_end:
    cmp x1, x3
    b.ne .Lb_then
    mov x5, #98
    mov x10, #1
    and x11, x10, x27
    str x5, [x28, x11, lsl #3]
    b .Lb_end
.Lb_then:
    mov x5, #23
    mov x10, #1
    and x11, x10, x27
    str x5, [x28, x11, lsl #3]
.Lb_end:
    cmp x1, x3
    b.eq .Lc_then
    mov x6, #5
    mov x10, #2
    and x11, x10, x27
    str x6, [x28, x11, lsl #3]
    b .Lc_end
.Lc_then:
    mov x6, #97
    mov x10, #2
    and x11, x10, x27
    str x6, [x28, x11, lsl #3]
.Lc_end:
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    mov x10, #1
    and x11, x10, x27
    ldr x13, [x28, x11, lsl #3]
    mov x10, #2
    and x11, x10, x27
    ldr x14, [x28, x11, lsl #3]
    add x15, x12, x13
    add x16, x15, x14
    mov x9, #255
    and x0, x16, x9
    mov x8, #93
    svc #0
.section .bss
.balign 8
scratch:
.skip 64
