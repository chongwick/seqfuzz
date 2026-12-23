let total = 0;
for (let i = 0; i < 10; i++) {
  total = total + i;
  if (total > 20) total -= 3;
}
print(total);
