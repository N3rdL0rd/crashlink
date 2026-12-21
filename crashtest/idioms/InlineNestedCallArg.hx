class InlineNestedCallArg {
    static inline function sq(x:Int):Int return x * x;
    static inline function cube(x:Int):Int return sq(x) * x;
    static inline function f(a:Int, b:Int):Int return cube(a) + sq(b);
    static function main() {
        Sys.println(InlineNestedCallArg.f(2, 3));
        Sys.println(InlineNestedCallArg.f(0, 5));
    }
}
