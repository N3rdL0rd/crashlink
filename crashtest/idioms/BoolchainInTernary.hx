class BoolchainInTernary {
    static function f(a:Int, b:Int):Bool return a < b && b < 4;
    static function main() {
        var x = BoolchainInTernary.f(2, 3) ? "small" : "big";
        Sys.println(x);
        var y = BoolchainInTernary.f(5, 3) ? "small" : "big";
        Sys.println(y);
    }
}
