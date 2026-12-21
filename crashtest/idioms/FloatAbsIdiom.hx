class FloatAbsIdiom {
    static function dist(a:Float, b:Float):Float {
        var d = a - b;
        if (d < 0) d = -d;
        return d;
    }
    static function main() {
        Sys.println(FloatAbsIdiom.dist(3.0, 7.5));
        Sys.println(FloatAbsIdiom.dist(-2.0, 2.0));
    }
}
