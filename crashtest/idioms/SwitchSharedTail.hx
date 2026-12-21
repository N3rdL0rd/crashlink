class SwitchSharedTail {
    static function main() {
        for (i in 0...4) {
            switch (i) {
                case 0: Sys.println("a"); break;
                case 1: Sys.println("b"); break;
                case 2: Sys.println("c"); break;
                default: Sys.println("d"); break;
            }
            Sys.println("tail" + i);
        }
    }
}
