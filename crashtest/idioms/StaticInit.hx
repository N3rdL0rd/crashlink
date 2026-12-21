class StaticInit {
    public static var a:Int = 1;
    public static var b:Int = a + 1;
    public static var c:Int = StaticInit2.v;
    static function main() {
        Sys.println(StaticInit.a);
        Sys.println(StaticInit.b);
        Sys.println(StaticInit.c);
    }
}
class StaticInit2 {
    public static var v:Int = 42;
}
