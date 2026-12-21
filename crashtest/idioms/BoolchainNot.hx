class BoolchainNot {
    static function f(a:Int, b:Int):Bool return !(a < b) && !(a == b);
    static function main() {
        Sys.println(BoolchainNot.f(1, 2));
        Sys.println(BoolchainNot.f(3, 2));
        Sys.println(BoolchainNot.f(1, 1));
    }
}
