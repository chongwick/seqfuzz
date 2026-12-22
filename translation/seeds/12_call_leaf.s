.text
.global _start
_start:
    mov x0, #9
    mov x1, #14
    bl mix
    mov x19, x0
    mov x1, #3
    bl mix
    add x12, x0, x19
    mov x9, #255
    and x0, x12, x9
    mov x8, #93
    svc #0
mix:
    add x9, x0, x1
    mul x10, x9, x0
    eor x0, x10, x1
    ret
