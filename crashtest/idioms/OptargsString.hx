class OptargsString {
    static function f(s:String = "def"):String return "[" + s + "]";
    static function main() {
        Sys.println(OptargsString.f());
        Sys.println(OptargsString.f("hi"));
    }
}
