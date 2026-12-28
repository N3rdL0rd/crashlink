class StructFuncField {
    static function main() {
        var s = { v: 5, get: function() return 10 };
        Sys.println(s.get() + s.v);
        s.v = 7;
        Sys.println(s.get() + s.v);
        var f = s.get;
        Sys.println(f());
    }
}
