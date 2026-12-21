class DeclAfterCall {
    static function f(x:Int):Int return x * x;
    static function main() {
        Sys.println(DeclAfterCall.f(3));
        var late = DeclAfterCall.f(4);
        Sys.println(late);
    }
}
