class InlineChain {
    static inline function inner(x:Int):Int return x * 2;
    static inline function mid(x:Int):Int return inner(x) + 1;
    static inline function outer(x:Int):Int return mid(x) - 1;
    static function main() {
        Sys.println(InlineChain.outer(3));
        Sys.println(InlineChain.outer(-2));
    }
}
