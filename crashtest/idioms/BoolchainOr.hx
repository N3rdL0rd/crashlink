class BoolchainOr {
    static function f(x:Int, y:Int, z:Int):Bool {
        return x < 0 || x >= y || z == 0;
    }
    static function main() {
        Sys.println(BoolchainOr.f(3, 5, 1));
        Sys.println(BoolchainOr.f(3, 5, 7));
        Sys.println(BoolchainOr.f(9, 5, 1));
    }
}
