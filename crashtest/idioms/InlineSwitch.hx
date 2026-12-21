class InlineSwitch {
    static inline function day(d:Int):String {
        switch (d) {
            case 1: return "mon";
            case 5: return "fri";
            default: return "other";
        }
    }
    static function main() {
        Sys.println(InlineSwitch.day(1));
        Sys.println(InlineSwitch.day(5));
        Sys.println(InlineSwitch.day(9));
    }
}
