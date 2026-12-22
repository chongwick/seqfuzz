.text
.global _start
_start:
    mov x0, #6
    mov x1, #7
    mul x0, x0, x1
    mov x8, #93
    svc #0
