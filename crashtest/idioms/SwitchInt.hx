class SwitchInt {
    static function ce(x:Int):String {
        switch (x) {
            case 0: return "zero";
            case 1: return "one";
            case 2: return "two";
            case 3: return "three";
            default: return "many";
        }
    }
    static function main() {
        for (i in 0...5) Sys.println(ce(i));
        Sys.println(ce(99));
    }
}
