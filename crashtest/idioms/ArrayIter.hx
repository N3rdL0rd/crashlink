class ArrayIter {
    static function main() {
        var a = [1, 2, 3, 4];
        var m = a.map(function(x:Int) return x * 2);
        Sys.println(m.join(","));
        var f = a.filter(function(x:Int) return x % 2 == 0);
        Sys.println(f.join(","));
        var s = 0;
        for (v in a) s += v;
        Sys.println(s);
        var g = a.filter(function(x:Int) return x > 2).map(function(x:Int) return x + 1);
        Sys.println(g.join(","));
    }
}
