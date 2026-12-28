class NullChecks {
    static function main() {
        var s:Null<String> = null;
        Sys.println(s == null);
        if (s != null) Sys.println(s.length); else Sys.println("was null");
        s = "x";
        if (s != null) Sys.println(s.length);
        var t = s == null ? "n" : s;
        Sys.println(t);
    }
}
