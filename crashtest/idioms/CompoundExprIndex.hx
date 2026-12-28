class CompoundExprIndex {
    static function main() {
        var a = [10, 20, 30];
        var i = 1;
        a[i - 1] += a[i];
        Sys.println(a.join(","));
        a[i] %= 7;
        Sys.println(a[1]);
    }
}
