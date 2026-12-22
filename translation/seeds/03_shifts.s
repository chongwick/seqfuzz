.text
.global _start
_start:
    mov x1, #0x1357
    mov x2, #13
    mov x3, #7
    mov x4, #67
    lsl x5, x1, x2
    lsr x6, x5, x3
    lsl x7, x1, x4
    lsr x12, x5, x4
    orr x13, x6, x7
    eor x14, x13, x12
    lsr x15, x14, x3
    add x16, x14, x15
    mov x9, #255
    and x0, x16, x9
    mov x8, #93
    svc #0
