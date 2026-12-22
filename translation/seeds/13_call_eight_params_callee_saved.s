.text
.global _start
_start:
    mov x19, #19
    mov x20, #20
    mov x0, #1
    mov x1, #2
    mov x2, #3
    mov x3, #4
    mov x4, #5
    mov x5, #6
    mov x6, #7
    mov x7, #8
    bl combine
    add x12, x0, x19
    add x13, x12, x20
    mov x9, #255
    and x0, x13, x9
    mov x8, #93
    svc #0
combine:
    stp x19, x20, [sp, #-16]!
    add x19, x0, x1
    mul x20, x2, x3
    sub x9, x5, x4
    lsl x10, x6, x9
    eor x11, x19, x20
    orr x12, x10, x7
    add x0, x11, x12
    ldp x19, x20, [sp], #16
    ret
