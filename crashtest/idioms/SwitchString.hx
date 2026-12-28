class SwitchString {
    static function f(s:String):Int {
        switch (s) {
            case "red": return 1;
            case "green": return 2;
            case "blue": return 3;
            default: return 0;
        }
    }
    static function main() {
        Sys.println(SwitchString.f("red"));
        Sys.println(SwitchString.f("blue"));
        Sys.println(SwitchString.f("green"));
    }
}
