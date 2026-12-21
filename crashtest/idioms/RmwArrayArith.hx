class RmwArrayArith {
    static function main() {
        var a = [10, 20, 30];
        a[1] = a[1] + 5;
        a[2] += a[0];
        Sys.println(a.join(","));
    }
}
