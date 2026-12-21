class StructInArray {
    static function main() {
        var a = [{x:1,y:2}, {x:3,y:4}];
        var s = 0;
        for (p in a) s += p.x * p.y;
        Sys.println(s);
        a[0].x = 10;
        Sys.println(a[0].x);
    }
}
