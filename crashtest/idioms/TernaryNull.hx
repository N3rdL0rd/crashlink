class TernaryNull {
    static function main() {
        var s:Null<String> = null;
        var t:String = s == null ? "empty" : s;
        Sys.println(t);
        var u = (s == null ? "x" : s) + "!";
        Sys.println(u);
    }
}
