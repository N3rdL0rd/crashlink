class OptargsDep {
    static function f(a:Int, b:Int = 20):Int return a + b;
    static function g():Int return f(3) + f(3, 4);
    static function main() {
        Sys.println(f(3));
        Sys.println(f(3, 4));
        Sys.println(g());
        Sys.println(f(1, 2) + f(10));
    }
}
