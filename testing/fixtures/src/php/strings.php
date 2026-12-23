<?php
$name = "world";
$o = new stdClass;
$o->p = [1, 2];
echo "hello $name {$o->p[1]} \$x\n", 'single';
echo <<<EOT
heredoc $name
  and ${name} done
EOT;
echo <<<'EOT'
raw $name
EOT;
print "bye";
