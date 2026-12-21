class OptargsMiddle {
    static function f(a:Int, ?b:Int, c:String):String return a + ":" + (b == null ? "-" : "" + b) + ":" + c;
    static function main() {
        Sys.println(OptargsMiddle.f(1, "x"));
        Sys.println(OptargsMiddle.f(1, null, "x"));
        Sys.println(OptargsMiddle.f(1, 9, "x"));
    }
}
