class CompoundArray {
    static function main() {
        var a = [1, 2, 3];
        a[0] += 10;
        a[1] *= 5;
        a[2] -= 1;
        Sys.println(a.join(","));
        a[0] = Std.int(a[0] / 2);
        Sys.println(a[0]);
        var f = [1.5, 2.5];
        f[0] /= 0.5;
        Sys.println(f[0]);
    }
}
