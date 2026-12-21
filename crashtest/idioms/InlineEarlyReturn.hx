class InlineEarlyReturn {
    static inline function sign(x:Int):Int {
        if (x > 0) return 1;
        if (x < 0) return -1;
        return 0;
    }
    static function main() {
        Sys.println(InlineEarlyReturn.sign(5));
        Sys.println(InlineEarlyReturn.sign(-5));
        Sys.println(InlineEarlyReturn.sign(0));
    }
}
