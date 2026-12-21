class DeclInBranches {
    static function main() {
        var r:Int;
        if (true) {
            var t = 5;
            r = t * 2;
        } else {
            var t = 7;
            r = t * 3;
        }
        Sys.println(r);
    }
}
