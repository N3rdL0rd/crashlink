class DeclLoopScope {
    static function main() {
        var total = 0;
        for (i in 0...4) {
            var d = i * i;
            total += d;
        }
        Sys.println(total);
    }
}
