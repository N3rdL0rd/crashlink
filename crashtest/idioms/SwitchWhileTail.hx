class SwitchWhileTail {
    static function main() {
        var i = 0;
        var r = 0;
        while (i < 6) {
            switch (i % 3) {
                case 0: r += 1;
                case 1: r += 2;
                default: r += 3;
            }
            i++;
            Sys.println(r);
        }
    }
}
