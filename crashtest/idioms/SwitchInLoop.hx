class SwitchInLoop {
    static function main() {
        for (i in 0...6) {
            switch (i % 3) {
                case 0: continue;
                case 1: Sys.println("one" + i); break;
                default: Sys.println("two" + i); break;
            }
        }
    }
}
