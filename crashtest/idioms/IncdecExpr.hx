class IncdecExpr {
    static function main() {
        var i = 5;
        var a = i++ + ++i;
        Sys.println(a);
        Sys.println(i);
        var b = i-- * 2;
        Sys.println(b + " " + i);
    }
}
