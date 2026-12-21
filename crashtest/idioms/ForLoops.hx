class ForLoops {
    static function main() {
        var s = 0;
        for (i in 0...10) s += i;
        Sys.println(s);
        var t = 0;
        var k = 10;
        while (k > 0) { t += k; k--; }
        Sys.println(t);
        var u = 0;
        var i = 0;
        while (i < 5) { u += i; i++; }
        Sys.println(u);
        var j = 0;
        do { j++; } while (j < 3);
        Sys.println(j);
    }
}
