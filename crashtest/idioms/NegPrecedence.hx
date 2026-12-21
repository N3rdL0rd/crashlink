class NegPrecedence {
    static function main() {
        var x = -3;
        Sys.println(-x);
        Sys.println(-(x + 1));
        Sys.println(-x * 2);
        Sys.println((-x) * 2);
        var y = - -x;
        Sys.println(y);
    }
}
