class CompoundString {
    static function main() {
        var s = "a";
        s += "b";
        s += "c";
        Sys.println(s);
        s += s;
        Sys.println(s);
    }
}
