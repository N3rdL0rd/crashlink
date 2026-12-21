class RmwArrayOr {
    static function main() {
        var a = [1, 2, 4];
        a[0] = a[0] | 8;
        Sys.println(a[0]);
        a[1] |= 1;
        Sys.println(a[1]);
        a[2] = a[2] & 6;
        Sys.println(a[2]);
    }
}
