class ArrayCopy {
    static function main() {
        var a = [1, 2, 3];
        var b = a.copy();
        b[0] = 99;
        Sys.println(a[0] + " " + b[0]);
        var c = a.slice(1);
        Sys.println(c.join(","));
    }
}
