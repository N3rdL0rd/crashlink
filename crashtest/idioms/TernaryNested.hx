class TernaryNested {
    static function main() {
        var a = 1; var b = 2; var c = 3;
        Sys.println(a > b ? (b > c ? "bc" : "ac") : "ab");
        Sys.println(a < b ? a < c ? "abc" : "acb" : "bac");
    }
}
