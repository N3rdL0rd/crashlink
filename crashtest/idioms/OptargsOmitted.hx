class OptargsOmitted {
    static function f(x:Int = 10):Int return x * 2;
    static function main() {
        Sys.println(OptargsOmitted.f());
        Sys.println(OptargsOmitted.f(5));
    }
}
