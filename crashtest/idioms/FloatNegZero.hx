class FloatNegZero {
    static function main() {
        var z = -0.0;
        Sys.println(1 / z < 0);
        var p = 0.0;
        Sys.println(1 / p > 0);
        Sys.println(z == p);
    }
}
