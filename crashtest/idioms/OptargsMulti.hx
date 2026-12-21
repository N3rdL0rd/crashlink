class OptargsMulti {
    static function f(a:Int = 10, b:Int = 20, c:Int = 30):Int return a + b + c;
    static function main() {
        Sys.println(OptargsMulti.f());
        Sys.println(OptargsMulti.f(1));
        Sys.println(OptargsMulti.f(1, 2));
        Sys.println(OptargsMulti.f(1, 2, 3));
    }
}
