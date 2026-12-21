class GenericFunc {
    static function id<T>(x:T):T return x;
    static function pair<A, B>(a:A, b:B):String return "" + a + b;
    static function main() {
        Sys.println(GenericFunc.id(5));
        Sys.println(GenericFunc.id("x"));
        Sys.println(GenericFunc.pair(1, "a"));
    }
}
