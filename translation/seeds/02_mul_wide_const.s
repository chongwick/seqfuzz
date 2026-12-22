.text
.global _start
_start:
    movz x1, #0xbeef
    movk x1, #0xdead, lsl #16
    movk x1, #0x1234, lsl #32
    movk x1, #0x8765, lsl #48
    movz x2, #0x9e37
    movk x2, #0x79b9, lsl #16
    mul x3, x1, x2
    mul x4, x3, x3
    add x5, x4, x1
    mov x6, #29
    lsr x7, x5, x6
    eor x12, x7, x5
    mov x9, #255
    and x0, x12, x9
    mov x8, #93
    svc #0
