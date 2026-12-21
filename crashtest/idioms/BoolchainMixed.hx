class BoolchainMixed {
    static function f(a:Int, b:Int, c:Int):Bool {
        return a != 0 && (b > 1 || c < 0) && a + b + c > 3;
    }
    static function main() {
        Sys.println(BoolchainMixed.f(1, 2, 3));
        Sys.println(BoolchainMixed.f(1, 2, 0));
        Sys.println(BoolchainMixed.f(0, 2, 3));
    }
}
