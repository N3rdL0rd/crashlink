class BoolchainNestedParens {
    static function f(a:Bool, b:Bool, c:Bool):Bool return (a || b) && (b || c) && !(a && c);
    static function main() {
        Sys.println(BoolchainNestedParens.f(true, false, true));
        Sys.println(BoolchainNestedParens.f(true, true, false));
    }
}
