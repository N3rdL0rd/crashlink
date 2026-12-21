class IncdecArray {
    static function main() {
        var a = [1, 2, 3];
        a[1]++;
        Sys.println(a[1]);
        ++a[2];
        Sys.println(a[2]);
        var i = 0;
        a[i + 1]--;
        Sys.println(a.join(","));
    }
}
