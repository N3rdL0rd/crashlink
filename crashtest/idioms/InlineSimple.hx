class InlineSimple {
    static inline function add(a:Int, b:Int):Int return a + b;
    static function main() {
        Sys.println(InlineSimple.add(2, 3));
        Sys.println(InlineSimple.add(-1, 1));
    }
}
