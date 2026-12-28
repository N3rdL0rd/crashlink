class MapBasic {
    static function main() {
        var m = new Map<String, Int>();
        m.set("a", 1);
        m.set("b", 2);
        Sys.println(m.get("a") + m.get("b"));
        Sys.println(m.exists("a"));
        m.remove("a");
        Sys.println(m.exists("a"));
    }
}
