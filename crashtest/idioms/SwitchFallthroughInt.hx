class SwitchFallthroughInt {
    static function main() {
        for (i in 1...6) {
            var s = "";
            switch (i) {
                case 1: s += "a";
                case 2: s += "b";
                case 3: s += "c"; break;
                default: s += "d";
            }
            Sys.println(i + "=" + s);
        }
    }
}
