class BoolAsInt {
    static function main() {
        var b = true;
        Sys.println(b ? 1 : 0);
        Sys.println(!b ? 1 : 0);
        var x = b ? 10 : 20;
        Sys.println(x);
    }
}
