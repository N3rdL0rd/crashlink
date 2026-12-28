class IntAbsIdiom {
    static function d(a:Int, b:Int):Int {
        var v = a - b;
        if (v < 0) v = -v;
        return v;
    }
    static function main() {
        Sys.println(IntAbsIdiom.d(3, 7));
        Sys.println(IntAbsIdiom.d(-2, 2));
        Sys.println(IntAbsIdiom.d(0, 0));
    }
}
