class Recursion {
    static function fact(n:Int):Int return n <= 1 ? 1 : n * fact(n - 1);
    static function fib(n:Int):Int return n < 2 ? n : fib(n - 1) + fib(n - 2);
    static function main() {
        Sys.println(Recursion.fact(5));
        Sys.println(Recursion.fact(1));
        Sys.println(Recursion.fib(10));
    }
}
