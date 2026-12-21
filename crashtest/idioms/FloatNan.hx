class FloatNan {
    static function main() {
        var nan = 0.0 / 0.0;
        Sys.println(nan == nan);
        Sys.println(nan != nan);
        Sys.println(nan < 1.0);
        Sys.println(!(nan < 1.0));
        var inf = 1.0 / 0.0;
        Sys.println(inf > 1e308);
    }
}
