x = 3
alias old_puts puts
v = (x == 1)..(x == 2) ? 1 : 2
undef old_puts
list = `true`
ok = { **{ a: 1 } }
call(**ok)
p v, list
