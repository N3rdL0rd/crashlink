class RmwArrayCallArg {
    static function b():Int return 40;
    static function main() {
        var a = [1, 2, 3];
        a[0] = a[0] + RmwArrayCallArg.b();
        Sys.println(a[0]);
    }
}
