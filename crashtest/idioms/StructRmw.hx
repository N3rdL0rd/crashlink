class StructRmw {
    static function main() {
        var p = { x: 1, y: 2 };
        p.x += p.y;
        Sys.println(p.x);
        p.y *= 3;
        Sys.println(p.y);
    }
}
