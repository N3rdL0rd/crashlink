class InlineLoop {
    static inline function sumTo(n:Int):Int {
        var s = 0;
        var i = 1;
        while (i <= n) { s += i; i++; }
        return s;
    }
    static function main() {
        Sys.println(InlineLoop.sumTo(10));
        Sys.println(InlineLoop.sumTo(100));
    }
}
