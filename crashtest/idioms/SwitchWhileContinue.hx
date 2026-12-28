class SwitchWhileContinue {
    static function main() {
        var i = 0;
        var r = 0;
        while (i < 9) {
            switch (i % 3) {
                case 0: r += 1; i += 3; continue;
                case 1: r += 2;
                default: r += 3;
            }
            i++;
            Sys.println(i + ":" + r);
        }
    }
}
