<?php
class MyError extends Exception {}
function risky($n) {
    try {
        if ($n > 1) throw new MyError("deep", $n);
        return $n;
    } catch (TypeError | ValueError $e) {
        echo "never";
    } catch (MyError $e) {
        throw new LogicException($e->getMessage(), 1, $e);
    } finally {
        echo "finally\n";
    }
}
try { risky(1); risky(2); } catch (Exception) { echo "caught\n"; }
$v = null;
try { $w = $v ?? throw new Exception("none"); } catch (Exception $e) { echo $e->getMessage(); }
