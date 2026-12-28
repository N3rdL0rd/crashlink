class RmwStructField {
    static function main() {
        var p = { v: 5 };
        p.v = p.v + 10;
        Sys.println(p.v);
        p.v += 1;
        Sys.println(p.v);
    }
}
