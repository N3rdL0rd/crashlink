class ArrayFloat {
    static function main() {
        var a = [1.5, 2.5, -0.5];
        var s = 0.0;
        for (v in a) s += v;
        Sys.println(s);
        a[0] *= 2;
        Sys.println(a[0]);
    }
}
