class ArrayBool {
    static function main() {
        var a = [true, false, true];
        var n = 0;
        for (b in a) if (b) n++;
        Sys.println(n);
        a[1] = true;
        Sys.println(a.indexOf(true));
    }
}
