class ArrayMethods {
    static function main() {
        var a = [3, 1, 2];
        a.sort(function(x:Int, y:Int) return x - y);
        Sys.println(a.join(","));
        Sys.println(a.indexOf(2));
        Sys.println(a.indexOf(9));
        a.remove(1);
        Sys.println(a.join(","));
        a.insert(0, 9);
        Sys.println(a.join(","));
        Sys.println(a.copy().join("-"));
    }
}
