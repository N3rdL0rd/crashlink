class BoolchainIf {
    static function f(x:Int, y:Int, w:Int):Bool {
        return x < y && y < w;
    }
    static function main() {
        Sys.println(BoolchainIf.f(3, 5, 10));
        Sys.println(BoolchainIf.f(7, 5, 10));
        Sys.println(BoolchainIf.f(3, 5, 2));
    }
}
