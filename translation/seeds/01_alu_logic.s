.text
.global _start
_start:
    mov x1, #100
    mov x2, #58
    add x3, x1, x2
    sub x4, x3, x2
    and x5, x3, x4
    orr x6, x5, x2
    eor x7, x6, x1
    add x12, x7, x3
    mov x9, #255
    and x0, x12, x9
    mov x8, #93
    svc #0
