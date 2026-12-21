class FloatNegation {
    static function main() {
        var a = 1.5; var b = 2.5;
        Sys.println(!(a < b));
        Sys.println(!(a > b));
        Sys.println(a < b ? "lt" : "ge");
        var c = -a;
        Sys.println(c);
        Sys.println(-(-c));
    }
}
