class OptargsFloatBool {
    static function f(x:Float = 0.5, flag:Bool = false):String return x + (flag ? "!" : "?");
    static function main() {
        Sys.println(OptargsFloatBool.f());
        Sys.println(OptargsFloatBool.f(1.5));
        Sys.println(OptargsFloatBool.f(1.5, true));
    }
}
