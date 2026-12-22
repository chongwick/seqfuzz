.text
.global _start
_start:
    mov x1, #77
    mov x2, x1
    neg x3, x2
    mvn x4, x3
    mvn x5, x1
    neg x6, x5
    add x7, x4, x6
    sub x12, x7, x3
    mov x13, x12
    mov x9, #255
    and x0, x13, x9
    mov x8, #93
    svc #0
