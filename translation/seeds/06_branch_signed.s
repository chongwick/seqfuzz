.text
.global _start
_start:
    adr x28, scratch
    mov x27, #7
    mov x1, #5
    neg x2, x1
    mov x3, #3
    cmp x2, x3
    b.lt .La_then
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
    cmp x3, x2
    b.gt .Lb_then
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
    cmp x1, x1
    b.ge .Lc_then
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
    cmp x2, x2
    b.le .Ld_then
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
    cmp x3, x2
    b.lt .Le_then
    b .Le_end
.Le_then:
    mov x14, #16
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    orr x13, x12, x14
    mov x10, #0
    and x11, x10, x27
    str x13, [x28, x11, lsl #3]
.Le_end:
    cmp x2, x3
    b.gt .Lf_then
    b .Lf_end
.Lf_then:
    mov x14, #32
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    orr x13, x12, x14
    mov x10, #0
    and x11, x10, x27
    str x13, [x28, x11, lsl #3]
.Lf_end:
    cmp x2, x1
    b.ge .Lg_then
    b .Lg_end
.Lg_then:
    mov x14, #64
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    orr x13, x12, x14
    mov x10, #0
    and x11, x10, x27
    str x13, [x28, x11, lsl #3]
.Lg_end:
    cmp x1, x2
    b.le .Lh_then
    b .Lh_end
.Lh_then:
    mov x14, #128
    mov x10, #0
    and x11, x10, x27
    ldr x12, [x28, x11, lsl #3]
    orr x13, x12, x14
    mov x10, #0
    and x11, x10, x27
    str x13, [x28, x11, lsl #3]
.Lh_end:
    mov x10, #0
    and x11, x10, x27
    ldr x15, [x28, x11, lsl #3]
    mov x9, #255
    and x0, x15, x9
    mov x8, #93
    svc #0
.section .bss
.balign 8
scratch:
.skip 64
