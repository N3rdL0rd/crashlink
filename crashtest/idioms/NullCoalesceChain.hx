class NullCoalesceChain {
    static function main() {
        var a:Null<Int> = null;
        var b:Null<Int> = null;
        var c = a == null ? (b == null ? 42 : b) : a;
        Sys.println(c);
        b = 7;
        Sys.println(a == null ? (b == null ? 42 : b) : a);
        a = 1;
        Sys.println(a == null ? (b == null ? 42 : b) : a);
    }
}
