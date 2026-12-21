class OptargsTwoCallers {
    static function f(a:Int = 1, b:Int = 2):Int return a * 10 + b;
    static function g():Int return f();
    static function h():Int return f(5);
    static function main() {
        Sys.println(g());
        Sys.println(g());
        Sys.println(h());
        Sys.println(f());
        Sys.println(f(0, 0));
    }
}
