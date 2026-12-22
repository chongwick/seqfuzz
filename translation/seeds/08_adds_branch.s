.text
.global _start
_start:
    adr x28, scratch
    mov x27, #7
    mov x1, #33
    neg x2, x1
    mov x3, #4
    adds x4, x1, x2
    b.eq .La_then
    b .La_end
.La_then:
    mov x14, #1
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    orr x13, x12, x14
    mov x10, #0
    and x11, x10, x27
    str x13, [x28, x11, lsl #3]
.La_end:
    adds x5, x1, x3
    b.ne .Lb_then
    b .Lb_end
.Lb_then:
    mov x14, #2
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    orr x13, x12, x14
    mov x10, #0
    and x11, x10, x27
    str x13, [x28, x11, lsl #3]
.Lb_end:
    adds x6, x2, x3
    b.lt .Lc_then
    b .Lc_end
.Lc_then:
    mov x14, #4
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    orr x13, x12, x14
    mov x10, #0
    and x11, x10, x27
    str x13, [x28, x11, lsl #3]
.Lc_end:
    adds x7, x2, x3
    b.ge .Ld_then
    b .Ld_end
.Ld_then:
    mov x14, #8
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    orr x13, x12, x14
    mov x10, #0
    and x11, x10, x27
    str x13, [x28, x11, lsl #3]
.Ld_end:
    mov x10, #0
    and x11, x10, x27
    ldr x15, [x28, x11, lsl #3]
    add x16, x15, x4
    add x17, x16, x5
    add x18, x17, x6
    add x19, x18, x7
    mov x9, #255
    and x0, x19, x9
    mov x8, #93
    svc #0
.section .bss
.balign 8
scratch:
.skip 64
