class OptargsExplicit {
    static function f(x:Int = 10):Int return x + 1;
    static function main() {
        Sys.println(OptargsExplicit.f(7));
        Sys.println(OptargsExplicit.f(10));
        Sys.println(OptargsExplicit.f(0));
    }
}
