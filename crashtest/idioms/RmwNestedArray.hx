class RmwNestedArray {
    static function main() {
        var a = [[1, 2], [3, 4]];
        a[0][0] = a[0][0] * 10;
        a[1][1] += a[0][1];
        Sys.println(a[0][0] + " " + a[1][1]);
    }
}
