class BoolchainReturnIf {
    static function f(a:Int, b:Int):Bool return a < b && a > 0;
    static function g(a:Int, b:Int):Bool return !(a >= b);
    static function main() {
        if (BoolchainReturnIf.f(1, 2)) Sys.println("yes");
        if (BoolchainReturnIf.f(5, 2)) Sys.println("yes"); else Sys.println("no");
        Sys.println(BoolchainReturnIf.g(3, 4));
    }
}
