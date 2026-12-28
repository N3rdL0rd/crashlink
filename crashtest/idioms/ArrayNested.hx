class ArrayNested {
    static function main() {
        var a = [[1, 2], [3], [4, 5, 6]];
        var s = 0;
        for (inner in a) for (v in inner) s += v;
        Sys.println(s);
        a[0].push(9);
        Sys.println(a[0].join(","));
    }
}
