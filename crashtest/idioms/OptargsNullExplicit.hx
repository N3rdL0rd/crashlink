class OptargsNullExplicit {
    static function f(?x:Int):Int return x == null ? 0 : x * 3;
    static function main() {
        Sys.println(OptargsNullExplicit.f(null));
        Sys.println(OptargsNullExplicit.f(8));
    }
}
