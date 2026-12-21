class IncdecNestedIndex {
    static function main() {
        var a = [[1, 2], [3, 4]];
        a[0][1]++;
        Sys.println(a[0][1]);
        var i = 1;
        a[i - 1][i]--;
        Sys.println(a[0][1] + a[1][0]);
    }
}
