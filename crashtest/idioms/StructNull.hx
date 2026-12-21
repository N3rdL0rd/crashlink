class StructNull {
    static function main() {
        var s:Null<{x:Int}> = null;
        if (s == null) Sys.println("null");
        s = { x: 42 };
        Sys.println(s.x);
    }
}
