class DeclUnusedLater {
    static function main() {
        var keep = 1;
        var drop = 99;
        Sys.println(keep + drop);
        var after = keep * 2;
        Sys.println(after);
    }
}
