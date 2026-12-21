class SwitchNested {
    static function f(a:Int, b:Int):String {
        switch (a) {
            case 1:
                switch (b) {
                    case 1: return "11";
                    case 2: return "12";
                    default: return "1x";
                }
            case 2:
                switch (b) {
                    case 1: return "21";
                    default: return "2x";
                }
            default: return "other";
        }
    }
    static function main() {
        Sys.println(SwitchNested.f(1, 2));
        Sys.println(SwitchNested.f(2, 1));
        Sys.println(SwitchNested.f(3, 3));
    }
}
